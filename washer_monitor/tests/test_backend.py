import json
import os
import socket
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.request import urlopen

from python.backend import Endpoint, Sender, operating_status, workers
from python.monitor import Fleet, iso
from python.washer_service import handler, main

MAC = 'aabbccddeeff'
SENSOR = int.from_bytes(bytes.fromhex(MAC), 'little')


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        s = self.server
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        s.requests.append((self.path, body))
        s.entered.set()
        s.release.wait(3)
        if self.headers.get('X-ESP-Api-Key') != 'fixture':
            code = 401
        elif self.path not in (f'/api/v1/sensors/{MAC}/readings', '/api/v1/sensors/010000000000/readings'):
            code = 404
        elif (self.headers.get('Content-Type') != 'application/json'
              or set(body) != {'measured_at', 'operating_status'}
              or body['operating_status'] not in ('idle', 'starting', 'washing', 'rinsing',
                                                  'spinning', 'completed', 'working_unknown')
              or datetime.fromisoformat(body['measured_at']).tzinfo is None):
            code = 422
        else:
            stamp = datetime.fromisoformat(body['measured_at']).timestamp()
            code = 400 if stamp > s.now() else s.code
            if code == 204 and stamp > s.latest.get(self.path, -1):
                s.latest[self.path] = stamp
        self.send_response(code)
        self.end_headers()


@contextmanager
def serve(api=Receiver):
    with ThreadingHTTPServer(('127.0.0.1', 0), api) as s:
        s.url = f'http://127.0.0.1:{s.server_port}'
        s.requests, s.latest, s.now, s.code = [], {}, time.time, 204
        s.entered, s.release = threading.Event(), threading.Event()
        s.release.set()
        thread = threading.Thread(target=s.serve_forever, args=(.02,))
        thread.start()
        try:
            yield s
        finally:
            s.release.set()
            s.shutdown()
            thread.join()


def row(t, stage='washing'):
    return dict(washer_id=1, online=True, data_quality='valid', last_update=iso(t),
                stage=stage, status=stage if stage in ('completed', 'idle') else 'working')


class Backend(unittest.TestCase):
    def test_mapping(self):
        for stage in ('unknown', 'starting', 'washing', 'rinsing', 'spinning', 'completed', 'idle'):
            expected = 'working_unknown' if stage == 'unknown' else stage
            self.assertEqual(operating_status(row(1, stage)), expected)
        for override in [dict(status='unknown'), dict(online=False), dict(last_update=None),
                         *[dict(data_quality=q) for q in ('waiting','invalid','gap','offline')]]:
            self.assertIsNone(operating_status(row(1) | override))

    def test_all_status_changes_before_heartbeat(self):
        stages = ('idle', 'starting', 'washing', 'unknown', 'rinsing', 'spinning', 'completed', 'idle')
        with serve() as s:
            sender = Sender(Endpoint(s.url, 'fixture', 1), MAC, 60)
            for t, stage in enumerate(stages, 1):
                reason = 'first/recovered' if t == 1 else 'change'
                self.assertEqual(sender.tick(row(t, stage)), (reason, 204))
            expected = ('idle', 'starting', 'washing', 'working_unknown', 'rinsing',
                        'spinning', 'completed', 'idle')
            self.assertEqual(s.requests, [
                (f'/api/v1/sensors/{MAC}/readings', dict(measured_at=iso(t), operating_status=v))
                for t, v in enumerate(expected, 1)])

    def test_unreliable_snapshot_stops_heartbeat_until_recovery(self):
        for override in (dict(status='unknown'), dict(online=False), dict(last_update=None),
                         dict(data_quality='gap'), dict(data_quality='invalid'),
                         dict(stage='idle'), dict(stage='completed'), dict(stage='unexpected')):
            with self.subTest(override=override):
                endpoint = Mock()
                endpoint.post.return_value = 204
                sender = Sender(endpoint, MAC, 60)
                sender.tick(row(1, 'unknown'))
                endpoint.post.reset_mock()
                self.assertIsNone(sender.tick(row(61, 'unknown') | override))
                endpoint.post.assert_not_called()
                self.assertEqual(sender.tick(row(62, 'unknown')), ('first/recovered', 204))
                endpoint.post.assert_called_once_with(MAC, 'working_unknown', iso(62))

    def test_wire_and_heartbeat(self):
        with serve() as s:
            sender = Sender(Endpoint(s.url, 'fixture', 1), MAC, 60)
            for t in (1, 2, 60, 61, 61):
                sender.tick(row(t))
            sender.tick(row(62, 'spinning'))
            sender.tick(row(61, 'idle'))
            sender.tick(row(63) | dict(online=False))
            sender.tick(row(64, 'spinning'))
            self.assertEqual(s.requests, [(f'/api/v1/sensors/{MAC}/readings',
                dict(measured_at=iso(t), operating_status=v)) for t,v in
                [(1,'washing'), (61,'washing'), (62,'spinning'), (64,'spinning')]])

    def test_permanent(self):
        with serve() as s:
            for code in (401, 403, 400, 404, 422, 302):
                s.code = code if code != 401 else 204
                sender = Sender(Endpoint(s.url, 'wrong' if code == 401 else 'fixture', 1), MAC, 60)
                with self.assertLogs(level='ERROR') as logs:
                    self.assertEqual(sender.tick(row(1))[1], code)
                self.assertNotIn('wrong', str(logs.output))
                self.assertIsNone(sender.tick(row(100)))
            self.assertEqual(len(s.requests), 6)

    def test_backoff_latest_only(self):
        with serve() as s:
            sender = Sender(Endpoint(s.url, 'fixture', 1), MAC, 60)
            s.code = 503
            for t in (0, .5, 1, 4, 14, 44):
                sender.tick(row(1), lambda: t)
            self.assertEqual(len(s.requests), 4)
            for i in range(2, 5000):
                sender.tick(row(i), lambda: 43)
            s.code = 204
            sender.tick(row(5000, 'idle'), lambda: 44)
            self.assertEqual(len(s.requests), 5)
            self.assertEqual(s.requests[-1][1]['measured_at'], iso(5000))

    def test_timeout_and_network(self):
        with serve() as s:
            s.release.clear()
            sender = Sender(Endpoint(s.url, 'fixture', .1), MAC, 60)
            self.assertEqual(sender.tick(row(1))[1], 0)
        for failure in (socket.gaierror(), ConnectionResetError(), ConnectionRefusedError()):
            endpoint = Mock()
            endpoint.post.side_effect = [failure, 204]
            sender = Sender(endpoint, MAC, 60)
            self.assertEqual(sender.tick(row(1), lambda: 0)[1], 0)
            self.assertEqual(sender.tick(row(2), lambda: 1)[1], 204)

    def test_workers_and_get_during_slow_post(self):
        fleet = Fleet({1:SENSOR, 2:1}, 5, 150)
        stop = threading.Event()
        for machine in fleet.machines.values():
            machine.connected = True
            machine.quality = 'valid'
            machine.good = machine.last = time.time()
            machine.program.stage = 'idle'
        with serve() as s, serve(handler(lambda: fleet.snapshots(time.time()), None, 5)) as api:
            env = dict(WASHER_BACKEND_ENABLED='1', WASHER_BACKEND_KEY='fixture',
                       WASHER_BACKEND_URL=s.url, WASHER_BACKEND_DEVICES=f'1={MAC},2=010000000000')
            self.assertFalse(workers(fleet, stop, {}))
            for bad in ('1=010000000000', '3='+MAC, '1='+MAC+',1='+MAC):
                self.assertFalse(workers(fleet, stop, env | dict(WASHER_BACKEND_DEVICES=bad)))
            threads = workers(fleet, stop, env)
            s.release.clear()
            for th in threads:
                th.start()
            try:
                self.assertTrue(s.entered.wait(1))
                fleet.disconnect()
                with urlopen(api.url+'/api/v1/washers', timeout=1) as resp:
                    self.assertFalse(any(r['online'] for r in json.load(resp)))
                deadline = time.monotonic()+1
                while len(s.requests)<2 and time.monotonic()<deadline:
                    time.sleep(.01)
                self.assertEqual(len(set(path for path,_ in s.requests)), 2)
            finally:
                stop.set()
                s.release.set()
                for th in threads:
                    th.join(2)
                    self.assertFalse(th.is_alive())

    def test_modes(self):
        for mode in (['--mock'], ['--replay','unused.zip']):
            with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, WASHER_BACKEND_ENABLED='1'), \
                    patch('sys.argv', ['service','--data-dir',tmp]+mode), \
                    patch('python.washer_service.ThreadingHTTPServer'), patch('python.washer_service.RotatingFileHandler'), \
                    patch('python.washer_service.replay_packets', return_value=[]), patch('python.backend.workers') as start:
                main()
                start.assert_not_called()

    def test_url(self):
        for url in ('http://example.invalid','https://user@host','https://host/path','https://host?key=test'):
            with self.assertRaises(ValueError):
                Endpoint(url, 'fixture', 1)

    def test_live_service_frames_restart_and_shutdown(self):
        from python.protocol import Frame
        with tempfile.TemporaryDirectory() as tmp, serve() as s:
            env = dict(WASHER_BACKEND_ENABLED='1', WASHER_BACKEND_KEY='fixture',
                       WASHER_BACKEND_URL=s.url, WASHER_BACKEND_DEVICES='1='+MAC)
            argv = ['service','--port','0','--map',f'1={SENSOR}','--data-dir',tmp]
            def feed(fleet, recorder):
                start = time.time()-72
                for seq in range(300):
                    first = seq*24
                    samples = ((0,0,0,8192),)+((10000,0,0,8192),)*23
                    frame = Frame(1,3,SENSOR,1,seq,first,first*10000,0,0,0,samples)
                    fleet.packet(frame.encode(),start+(first+23)*.01)
                return client
            client = Mock()
            with patch.dict(os.environ, env), patch('sys.argv', argv), patch('logging.basicConfig'), \
                    patch('python.washer_service.RotatingFileHandler'), \
                    patch('python.washer_service.mqtt_source', side_effect=feed), \
                    patch.object(ThreadingHTTPServer,'serve_forever',side_effect=lambda: s.entered.wait(2)):
                main()
            self.assertEqual(len(s.requests),1)
            self.assertEqual(s.requests[0][1]['operating_status'],'idle')
            self.assertFalse(any(t.name=='backend-1' for t in threading.enumerate()))
            client.disconnect.assert_called_once()
            client.loop_stop.assert_called_once()
            from pathlib import Path
            restored = Fleet({1:SENSOR},5,150,Path(tmp)/'state.json')
            self.assertIsNone(operating_status(restored.snapshots(time.time())[0]))
