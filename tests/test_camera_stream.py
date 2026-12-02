"""Exercise camera integration without importing Pi hardware or starting the app."""
import ast
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class CameraStreamTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'app.py').read_text())
        wanted = {'apply_camera_flicker_control', 'start_camera_stream', 'mjpeg_stream',
                  'capture_photo', 'camera_stream'}
        nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
        for node in nodes:
            node.decorator_list = []
        self.ns = {'CAMERA_STREAM_SIZE': (1280, 720), 'CAMERA_STREAM_FPS': 15,
                   'CAMERA_FLICKER_PERIOD_US': 10000,
                   'CAMERA_OUTPUT': object(), 'JpegEncoder': Mock(), 'FileOutput': Mock()}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'app.py', 'exec'), self.ns)

    def test_stream_config_and_flicker_are_reapplied_on_restart(self):
        camera = Mock(camera_controls={'AeFlickerMode': (), 'AeFlickerPeriod': ()})
        controls = SimpleNamespace(AeFlickerModeEnum=SimpleNamespace(FlickerManual=1))
        with patch.dict(sys.modules, {'libcamera': SimpleNamespace(controls=controls)}):
            for _ in range(2):
                self.ns['start_camera_stream'](camera)
        self.assertEqual(camera.start_recording.call_count, 2)
        self.assertEqual(camera.create_video_configuration.call_args.kwargs['main'],
                         {'size': (1280, 720), 'format': 'XBGR8888'})
        camera.set_controls.assert_called_with({'AeFlickerMode': 1, 'AeFlickerPeriod': 10000})

    def test_unsupported_or_rejected_flicker_does_not_break_stream(self):
        camera = Mock(camera_controls={})
        self.ns['start_camera_stream'](camera)
        camera.set_controls.assert_not_called()
        camera.start_recording.assert_called_once()
        camera = Mock(camera_controls={'AeFlickerMode': (), 'AeFlickerPeriod': ()})
        camera.set_controls.side_effect = RuntimeError('unsupported firmware')
        controls = SimpleNamespace(AeFlickerModeEnum=SimpleNamespace(FlickerManual=1))
        with patch.dict(sys.modules, {'libcamera': SimpleNamespace(controls=controls)}):
            self.ns['start_camera_stream'](camera)
        camera.start_recording.assert_called_once()

    def test_multipart_lengths_match_each_jpeg_and_proxy_buffering_is_disabled(self):
        frames = [b'\xff\xd8first\xff\xd9', b'\xff\xd8second-longer\xff\xd9']
        self.ns['get_camera_frame'] = Mock(side_effect=[None, *frames])
        stream = self.ns['mjpeg_stream']()
        for jpeg in frames:
            headers, body = next(stream).split(b'\r\n\r\n', 1)
            self.assertIn(f'Content-Length: {len(jpeg)}'.encode(), headers)
            self.assertTrue(headers.startswith(b'--frame\r\nContent-Type: image/jpeg'))
            self.assertEqual(body, jpeg + b'\r\n')
        stream.close()
        self.ns.update(CAMERA=object(), StreamingResponse=Mock())
        self.ns['camera_stream']()
        self.assertEqual(self.ns['StreamingResponse'].call_args.kwargs['headers']['X-Accel-Buffering'], 'no')

    def test_failed_still_capture_restores_stream(self):
        from contextlib import suppress
        from datetime import datetime
        camera = Mock()
        camera.capture_file.side_effect = OSError('disk full')
        restart = Mock()
        self.ns.update(CAMERA=camera, CAMERA_LOCK=threading.Lock(), PHOTO_DIR=Path('/unused'),
                       CAMERA_PHOTO_SIZE=(3280, 2464), datetime=datetime, suppress=suppress,
                       sleep=Mock(), apply_camera_flicker_control=Mock(), start_camera_stream=restart)
        with self.assertRaisesRegex(OSError, 'disk full'):
            self.ns['capture_photo']()
        restart.assert_called_once_with(camera)


if __name__ == '__main__':
    unittest.main()
