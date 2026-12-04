import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import database


class HistoryTrendTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        db = patch.object(database, 'DB_PATH', Path(temporary.name) / 'plant.db')
        db.start()
        self.addCleanup(db.stop)
        self.now = 1800000000
        clock = patch.object(database.time, 'time', return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.base = (self.now - 1800) // 600 * 600
        database.init_db()

    def insert(self, stamp, temperature, humidity=None, lux=None):
        with database.get_connection() as db:
            db.execute('INSERT INTO measurements(timestamp, temperature, humidity, lux) VALUES(?,?,?,?)',
                       (stamp, temperature, humidity, lux))

    def test_mean_is_weighted_by_original_samples_and_extrema_are_retained(self):
        for offset, value in [(1, 10), (2, 10), (3, 10), (61, 30)]:
            self.insert(self.base + offset, value, 0 if offset == 1 else None, 0)
        point = database.get_history('24h', 'trend')[0]
        self.assertEqual(point['temperature'], 15)
        self.assertEqual((point['temperature_min'], point['temperature_max']), (10, 30))
        self.assertEqual(point['humidity'], 0)
        self.assertEqual(point['lux_min'], 0)
        self.assertIsNone(point['uv_mw_cm2'])
        self.assertIsNone(point['uv_mw_cm2_min'])
        self.assertEqual(point['sample_count'], 4)
        self.assertEqual(len(database.get_history('24h')), 2)
        with database.get_connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM measurements').fetchone()[0], 4)

    def test_missing_intervals_are_explicit_gaps(self):
        self.insert(self.base, 20)
        self.insert(self.base + 1200, 24)
        points = database.get_history('24h', 'trend')
        self.assertEqual(len(points), 3)
        self.assertEqual(points[1]['timestamp'], self.base + 600)
        self.assertEqual(points[1]['sample_count'], 0)
        for field in database.HISTORY_FIELDS:
            self.assertIsNone(points[1][field])
            self.assertIsNone(points[1][field + '_min'])
            self.assertIsNone(points[1][field + '_max'])

    def test_full_day_reduces_1440_points_to_144_without_deleting_rows(self):
        start = self.now - 86400
        with database.get_connection() as db:
            db.executemany('INSERT INTO measurements(timestamp,humidity) VALUES(?,?)',
                           [(start + i * 60, 50 if i % 2 else 70) for i in range(1440)])
        self.assertEqual(len(database.get_history('24h', 'detail')), 1440)
        trend = database.get_history('24h', 'trend')
        self.assertEqual(len(trend), 144)
        self.assertEqual(sum(point['sample_count'] for point in trend), 1440)
        self.assertTrue(all(point['humidity_min'] == 50 and point['humidity_max'] == 70 for point in trend))
        self.assertTrue(all(point['humidity'] == 60 for point in trend))

    def test_periods_are_independent_of_watering_and_future_rows_are_ignored(self):
        expected = {'24h': 600, '7d': 3600, '30d': 10800, '1y': 172800}
        detail = {'24h': 60, '7d': 600, '30d': 3600, '1y': 86400}
        self.insert(self.now + 10**9, 99)
        self.insert(self.now - 366 * 86400, 1)
        for period in expected:
            self.assertEqual(database.get_history_bucket_seconds(period, 'trend'), expected[period])
            self.assertEqual(database.get_history_bucket_seconds(period), detail[period])
            self.assertEqual(database.get_watering_series(period)['bucket_seconds'], detail[period])
            self.assertEqual(database.get_history(period, 'trend'), [])
        with self.assertRaises(ValueError):
            database.get_history('24h', 'invalid')

    def test_api_passes_resolution_and_keeps_watering_data(self):
        tree = ast.parse((Path(__file__).parents[1] / 'app.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'history')
        node.decorator_list = []
        class HTTPException(Exception):
            def __init__(self, status_code, detail): self.status_code = status_code
        ns = {'Query': lambda **kw: kw['default'], 'HTTPException': HTTPException,
              'get_history': Mock(return_value=[]), 'get_watering_series': Mock(return_value={'total_ml': [50, 70]}),
              'get_history_bucket_seconds': database.get_history_bucket_seconds}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'app.py', 'exec'), ns)
        result = ns['history']('24h', 'trend')
        self.assertEqual(result['bucket_seconds'], 600)
        self.assertEqual(result['watering']['total_ml'], [50, 70])
        ns['get_history'].assert_called_once_with('24h', resolution='trend')
        with self.assertRaises(HTTPException) as error:
            ns['history']('24h', 'invalid')
        self.assertEqual(error.exception.status_code, 422)
