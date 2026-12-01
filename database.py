import sqlite3
import time

from datetime import datetime
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "plant.db"

DB_PATH.parent.mkdir(
    parents=True,
    exist_ok=True
)


# =====================================================
# LICHT-KALIBRIERUNG
# =====================================================

# Vorläufige spektrale Schätzung, keine PPFD-Referenzkalibrierung.
# 52.5 Lux entsprechen ungefähr 1 µmol/m²/s PPFD.
LUX_PER_PPFD = 52.5


# SEN0501-Vergleich vom 30.09.2026 bei gleicher Dimmung:
# Wandposition ca. 4060 Lux; mittig 24 cm über dem Topf 18000–20000 Lux.
# Messseite am Referenzpunkt nach oben; Arbeitswert 19000 / 4060 ≈ 4.68.
# Gilt nur für diese Positionen, Ausrichtungen und Lampengeometrie.
CENTER_FACTOR = 4.68


# Ab diesem Lux-Wert gilt die Lampe als eingeschaltet.
LIGHT_ON_LUX = 100.0


# Wenn Messungen fehlen, wird nicht angenommen,
# dass die Lampe während eines langen Datenlochs
# permanent an war.
MAX_SAMPLE_GAP_SECONDS = 120


RANGES = {
    "24h": (
        24 * 60 * 60,
        60
    ),

    "7d": (
        7 * 24 * 60 * 60,
        10 * 60
    ),

    "30d": (
        30 * 24 * 60 * 60,
        60 * 60
    ),

    "1y": (
        365 * 24 * 60 * 60,
        24 * 60 * 60
    ),
}


def get_connection():

    connection = sqlite3.connect(
        DB_PATH
    )

    connection.row_factory = sqlite3.Row

    return connection


def init_db():

    with get_connection() as db:

        db.execute("""
            CREATE TABLE IF NOT EXISTS measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp INTEGER NOT NULL,
                temperature REAL,
                humidity REAL,
                vpd REAL,
                lux REAL,
                -- Legacy Enviro+ values; retained for historical measurements only.
                raw_temperature REAL,
                raw_humidity REAL,
                cpu_temperature REAL
            )
        """)

        columns = {
            row["name"]
            for row in db.execute(
                "PRAGMA table_info(measurements)"
            ).fetchall()
        }

        for column in (
            "soil_raw_1",
            "soil_raw_2",
            "soil_moisture_1",
            "soil_moisture_2",
            "uv_raw",
            "uv_mw_cm2"
        ):

            if column not in columns:

                db.execute(
                    "ALTER TABLE measurements "
                    "ADD COLUMN "
                    + column
                    + " REAL"
                )


        db.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_measurements_timestamp
            ON measurements(timestamp)
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS watering_events (
                event_id TEXT PRIMARY KEY,
                timestamp REAL NOT NULL,
                pot_id INTEGER NOT NULL CHECK (pot_id IN (1, 2)),
                duration_seconds REAL NOT NULL CHECK (duration_seconds > 0),
                flow_ml_s REAL NOT NULL CHECK (flow_ml_s > 0),
                trigger TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_watering_time ON watering_events(timestamp)")
        db.commit()


def insert_measurement(data):

    timestamp = int(
        time.time()
    )

    with get_connection() as db:

        db.execute("""
            INSERT INTO measurements (
                timestamp,
                temperature,
                humidity,
                vpd,
                lux,
                cpu_temperature,
                soil_raw_1,
                soil_raw_2,
                soil_moisture_1,
                soil_moisture_2,
                uv_raw,
                uv_mw_cm2
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            timestamp,

            data.get(
                "temperature"
            ),

            data.get(
                "humidity"
            ),

            data.get(
                "vpd"
            ),

            data.get(
                "lux"
            ),

            data.get(
                "cpu_temperature"
            ),

            data.get(
                "soil_raw_1"
            ),

            data.get(
                "soil_raw_2"
            ),

            data.get(
                "soil_moisture_1"
            ),

            data.get(
                "soil_moisture_2"
            ),
            data.get("uv_raw"),
            data.get("uv_mw_cm2")
        ))

        db.commit()


def get_history(
    range_name="24h"
):

    if range_name not in RANGES:
        range_name = "24h"

    seconds, bucket_size = (
        RANGES[range_name]
    )

    cutoff = (
        int(time.time())
        - seconds
    )

    with get_connection() as db:

        rows = db.execute("""
            SELECT

                CAST(
                    timestamp / ?
                    AS INTEGER
                ) * ? AS timestamp,

                AVG(temperature)
                    AS temperature,

                AVG(humidity)
                    AS humidity,

                AVG(vpd)
                    AS vpd,

                AVG(lux)
                    AS lux,

                AVG(uv_mw_cm2)
                    AS uv_mw_cm2,

                AVG(soil_moisture_1)
                    AS soil_moisture_1,

                AVG(soil_moisture_2)
                    AS soil_moisture_2

            FROM measurements

            WHERE timestamp >= ?

            GROUP BY
                CAST(
                    timestamp / ?
                    AS INTEGER
                )

            ORDER BY timestamp ASC
        """, (
            bucket_size,
            bucket_size,
            cutoff,
            bucket_size
        )).fetchall()


    return [
        {
            "timestamp":
                row["timestamp"],

            "temperature":
                round(
                    row["temperature"],
                    2
                )
                if row["temperature"]
                is not None
                else None,

            "humidity":
                round(
                    row["humidity"],
                    2
                )
                if row["humidity"]
                is not None
                else None,

            "vpd":
                round(
                    row["vpd"],
                    3
                )
                if row["vpd"]
                is not None
                else None,

            "lux":
                round(
                    row["lux"],
                    1
                )
                if row["lux"]
                is not None
                else None,

            "uv_mw_cm2": (
                round(row["uv_mw_cm2"], 6)
                if row["uv_mw_cm2"] is not None else None
            ),

            "soil_moisture_1":
                round(
                    row["soil_moisture_1"],
                    1
                )
                if row["soil_moisture_1"]
                is not None
                else None,

            "soil_moisture_2":
                round(
                    row["soil_moisture_2"],
                    1
                )
                if row["soil_moisture_2"]
                is not None
                else None
        }

        for row in rows
    ]


# =====================================================
# LICHT
# =====================================================

def lux_to_ppfd(lux):

    if lux is None:
        return 0.0

    lux = max(
        0.0,
        float(lux)
    )

    return (
        lux
        / LUX_PER_PPFD
    )


def lux_to_center_ppfd(lux):

    return (
        lux_to_ppfd(lux)
        * CENTER_FACTOR
    )


def get_light_today():

    now = datetime.now().astimezone()

    start_of_day = now.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0
    )

    start_timestamp = int(
        start_of_day.timestamp()
    )

    now_timestamp = int(
        time.time()
    )


    with get_connection() as db:

        rows = db.execute("""
            SELECT
                timestamp,
                lux

            FROM measurements

            WHERE timestamp >= ?

            ORDER BY timestamp ASC
        """, (
            start_timestamp,
        )).fetchall()


    if not rows:

        return {
            "light_on_seconds": 0,

            "dli_sensor": 0.0,

            "dli_center": 0.0,

            "max_lux": 0.0,

            "max_ppfd_sensor": 0.0,

            "max_ppfd_center": 0.0,

            "samples": 0
        }


    light_on_seconds = 0

    dli_sensor = 0.0

    dli_center = 0.0


    lux_values = []


    for index, row in enumerate(rows):

        timestamp = int(
            row["timestamp"]
        )

        lux = float(
            row["lux"] or 0.0
        )

        lux = max(
            0.0,
            lux
        )

        lux_values.append(
            lux
        )


        if index + 1 < len(rows):

            next_timestamp = int(
                rows[index + 1][
                    "timestamp"
                ]
            )

        else:

            next_timestamp = (
                now_timestamp
            )


        interval = (
            next_timestamp
            - timestamp
        )


        if interval < 0:
            interval = 0


        interval = min(
            interval,
            MAX_SAMPLE_GAP_SECONDS
        )


        if lux >= LIGHT_ON_LUX:

            light_on_seconds += (
                interval
            )


        sensor_ppfd = (
            lux_to_ppfd(
                lux
            )
        )

        center_ppfd = (
            sensor_ppfd
            * CENTER_FACTOR
        )


        # PPFD × Sekunden / 1.000.000
        # ergibt mol/m²
        dli_sensor += (
            sensor_ppfd
            * interval
            / 1_000_000
        )

        dli_center += (
            center_ppfd
            * interval
            / 1_000_000
        )


    max_lux = max(
        lux_values
    )


    max_ppfd_sensor = (
        lux_to_ppfd(
            max_lux
        )
    )

    max_ppfd_center = (
        max_ppfd_sensor
        * CENTER_FACTOR
    )


    return {

        "light_on_seconds":
            int(
                light_on_seconds
            ),

        "dli_sensor":
            round(
                dli_sensor,
                2
            ),

        "dli_center":
            round(
                dli_center,
                2
            ),

        "max_lux":
            round(
                max_lux,
                1
            ),

        "max_ppfd_sensor":
            round(
                max_ppfd_sensor,
                1
            ),

        "max_ppfd_center":
            round(
                max_ppfd_center,
                1
            ),

        "samples":
            len(rows)
    }


# Only a future hardware driver may call this after a real pump run has stopped.
# Record actual elapsed time, including interrupted runs; never planned doses.
def record_watering_event(event_id, pot_id, timestamp, duration_seconds, flow_ml_s, trigger):
    import math
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 128:
        raise ValueError("Invalid event ID")
    if type(pot_id) is not int or pot_id not in (1, 2):
        raise ValueError("Invalid pot")
    for value in (timestamp, duration_seconds, flow_ml_s):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError("Invalid measurement")
    if not math.isfinite(duration_seconds * flow_ml_s) or timestamp > time.time() + 5:
        raise ValueError("Invalid event")
    if trigger not in ("manual", "automatic", "calibration"):
        raise ValueError("Invalid trigger")
    with get_connection() as db:
        # Retries must not double count; conflicting reuse is an error.
        values = (event_id, timestamp, pot_id, duration_seconds, flow_ml_s, trigger)
        old = db.execute("SELECT * FROM watering_events WHERE event_id = ?", (event_id,)).fetchone()
        if old is not None:
            if tuple(old) != values:
                raise ValueError("Conflicting event ID")
            return
        db.execute("INSERT INTO watering_events VALUES (?, ?, ?, ?, ?, ?)", values)


def get_watering_series(range_name="24h", now=None):
    """Sum logged doses per history bucket; independent of climate measurements."""
    if range_name not in RANGES:
        range_name = "24h"
    seconds, bucket = RANGES[range_name]
    end = int(time.time() if now is None else now)
    start = end - seconds
    with get_connection() as db:
        rows = db.execute("""
            SELECT CAST(timestamp / ? AS INTEGER) * ? AS bucket,
                   SUM(CASE WHEN pot_id = 1 THEN duration_seconds * flow_ml_s ELSE 0 END) AS ml_1,
                   SUM(CASE WHEN pot_id = 2 THEN duration_seconds * flow_ml_s ELSE 0 END) AS ml_2
            FROM watering_events
            WHERE timestamp >= ? AND timestamp <= ? AND trigger != 'calibration'
            GROUP BY CAST(timestamp / ? AS INTEGER)
            ORDER BY bucket
        """, (bucket, bucket, start, end, bucket)).fetchall()
    return {"estimated": True, "range": range_name, "bucket_seconds": bucket,
            "start": start, "end": end,
            "total_ml": [round(sum(row[key] for row in rows), 1) for key in ("ml_1", "ml_2")],
            "points": [{"timestamp": row["bucket"], "ml_1": round(row["ml_1"], 1),
                        "ml_2": round(row["ml_2"], 1)} for row in rows]}


def get_watering_history(now=None):
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("Europe/Zurich")
    current = datetime.fromtimestamp(time.time() if now is None else now, zone)
    today = current.date()
    dates = [today - timedelta(days=n) for n in range(6, -1, -1)]
    start = datetime.combine(dates[0], datetime.min.time(), tzinfo=zone).timestamp()
    end = current.timestamp()
    with get_connection() as db:
        # Calibration water is collected separately, not delivered to a pot.
        rows = db.execute(
            "SELECT * FROM watering_events WHERE timestamp >= ? AND timestamp <= ? "
            "AND trigger != 'calibration' ORDER BY timestamp",
            (start, end)
        ).fetchall()
        last = db.execute(
            "SELECT * FROM watering_events WHERE timestamp <= ? AND trigger != 'calibration' "
            "ORDER BY timestamp DESC, event_id DESC LIMIT 1", (end,)
        ).fetchone()
    days = {d.isoformat(): {"date": d.isoformat(), "ml": [0.0, 0.0], "counts": [0, 0]} for d in dates}
    for row in rows:
        day = days[datetime.fromtimestamp(row["timestamp"], zone).date().isoformat()]
        index = row["pot_id"] - 1
        day["ml"][index] += row["duration_seconds"] * row["flow_ml_s"]
        day["counts"][index] += 1
    for day in days.values():
        day["ml"] = [round(v, 1) for v in day["ml"]]
    return {
        "timezone": "Europe/Zurich", "estimated": True,
        "days": list(days.values()), "today_ml": days[today.isoformat()]["ml"],
        "last": None if last is None else {
            "timestamp": last["timestamp"], "pot_id": last["pot_id"],
            "ml": round(last["duration_seconds"] * last["flow_ml_s"], 1),
            "trigger": last["trigger"]
        }
    }

