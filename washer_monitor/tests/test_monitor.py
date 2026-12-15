import csv
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from python.program import Program
from python.monitor import Fleet,replay_packets
from python.protocol import Frame
from python.washer_service import handler,mock_states


class Scenario(unittest.TestCase):
    def setUp(self):
        self.p=Program(90)
        self.t=0

    def feed(self,state,n,drain=False):
        for _ in range(n):
            self.p.step(dict(valid=True,state=state,rpm=800 if state=='SPIN' else None,
                             rms_g=.02,max_peak_hz=.2 if drain else 10,entropy=.4),self.t)
            self.t+=1

    def test_idle_wash_rinse_intermediate_and_final(self):
        self.feed('REST',70)
        self.feed('ACTIVE',3)
        self.feed('REST',90)
        self.assertEqual(self.p.stage,'idle')
        self.feed('ACTIVE',20)
        self.assertEqual(self.p.stage,'starting')
        cycle=self.p.cycle
        for _ in range(3):
            self.feed('REST',5)
            self.feed('ACTIVE',10)
        self.assertEqual(self.p.stage,'washing')
        self.feed('REST',90)
        self.assertEqual(self.p.stage,'washing')
        for _ in range(2):
            self.feed('ACTIVE',18,True)
            self.feed('REST',8)
        self.assertEqual(self.p.stage,'rinsing')
        self.feed('SPIN',30)
        self.assertEqual(self.p.stage,'spinning')
        self.assertIsNone(self.p.due)
        for _ in range(3):
            self.feed('REST',8)
            self.feed('ACTIVE',10)
        self.assertEqual(self.p.stage,'rinsing')
        self.feed('SPIN',200)
        due=self.p.due
        self.assertIsNotNone(due)
        self.feed('SPIN',5)
        self.assertEqual(self.p.due,due)
        self.feed('REST',35)
        self.feed('ACTIVE',5)
        self.assertNotEqual(self.p.stage,'completed')
        self.feed('REST',62)
        self.assertEqual((self.p.stage,self.p.cycle),('completed',cycle))

    def test_cancel_unconfirmed_external_vibration(self):
        self.feed('REST',70)
        self.feed('ACTIVE',16)
        self.assertEqual(self.p.stage,'starting')
        self.feed('REST',95)
        self.assertEqual(self.p.stage,'idle')
        self.assertIsNone(self.p.cycle)

    def test_midcycle_and_gap(self):
        self.feed('ACTIVE',20)
        self.assertTrue(self.p.active_cycle)
        self.assertIsNone(self.p.started)
        self.assertEqual(self.p.stage,'unknown')
        self.feed('SPIN',190)
        self.assertIsNone(self.p.due)
        self.assertEqual(self.p.stage,'spinning')
        cycle=self.p.cycle
        self.p.gap()
        self.assertEqual((self.p.last,self.p.stage),('spinning','unknown'))
        self.feed('REST',65)
        self.assertFalse(self.p.final_spin)
        self.assertEqual(self.p.cycle,cycle)
        self.feed('REST',250)
        self.assertEqual(self.p.stage,'idle')


def frame(sensor,n,boot=1):
    samples=((0,0,0,16384),)+((10000,0,0,16384),)*23
    return Frame(0,3,sensor,boot,n,n*24,n*240000,0,0,0,samples).encode()


class Transport(unittest.TestCase):
    def test_drop_stale_reboot_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)/'state.json'
            fleet=Fleet({1:23,2:24},5,150,state)
            for n in range(320):
                fleet.packet(frame(23,n),100+n*.24)
            machine=fleet.machines[23]
            end=100+319*.24
            self.assertEqual(machine.snapshot(end)['stage'],'idle')
            self.assertIsNone(machine.snapshot(end)['rpm'])
            self.assertFalse(fleet.snapshots(end)[1]['online'])
            self.assertFalse(machine.snapshot(end+6)['online'])
            self.assertEqual(machine.snapshot(end+6)['stage'],'unknown')
            fleet.packet(frame(23,321),end+.48)
            self.assertEqual(machine.snapshot(end+.48)['stage'],'unknown')
            self.assertFalse(fleet.packet(frame(23,321),end+.49))
            fleet.packet(frame(23,0,boot=2),end+10)
            fleet.packet(frame(23,322),end+10.1)
            self.assertEqual(machine.boot,2)
            fresh=Fleet({1:23,2:24},5,150,state)
            self.assertFalse(fresh.snapshots(end+10)[0]['online'])
            fresh.packet(frame(23,322),end+11)
            self.assertFalse(fresh.snapshots(end+11)[0]['online'])
            with self.assertRaises(ValueError):
                fresh.packet(b'WL',end+12)

    def test_real_replay_prefix(self):
        source=Path('data/beko-800.zip')
        # First valid_window in the original 800 rpm features.csv was 1.
        expected={'valid_window':'1'}
        for t,packet in replay_packets(source):
            if packet.seq==369:
                fleet=Fleet({1:packet.sensor},5,150)
            rows=fleet.packet(packet.encode(),t)
            if rows:
                self.assertEqual(rows[0][1]['valid'],bool(int(expected['valid_window'])))
                self.assertEqual(rows[0][1]['state'],'UNKNOWN')
                break
        else:
            self.fail('missing first window')

    def test_restart_preserves_active_cycle_and_notice_latch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'state.json'
            fleet=Fleet({1:23},5,150,path)
            p=fleet.machines[23].program
            p.cycle='cycle-1'
            p.active_cycle=p.notified=True
            fleet.packet(frame(23,0),100)
            recovered=Fleet({1:23},5,150,path).machines[23].program
            self.assertEqual(recovered.cycle,p.cycle)
            self.assertTrue(recovered.notified)
            self.assertEqual(recovered.stage,'unknown')


class Contract(unittest.TestCase):
    def test_http_and_schema(self):
        schema=json.loads(Path('docs/openapi.json').read_text(encoding='utf-8-sig'))['components']['schemas']['Washer']
        for t in range(80):
            row=mock_states({1:23},t,0)[0]
            self.assertLessEqual(set(schema['required']),row.keys())
            for key,prop in schema['properties'].items():
                if 'enum' in prop:
                    self.assertIn(row[key],prop['enum'])
                if prop.get('format')=='date-time' and row[key]:
                    self.assertTrue(row[key].endswith('Z'))
        with ThreadingHTTPServer(('127.0.0.1',0),handler(lambda:[row],'test',5)) as http:
            worker=threading.Thread(target=http.serve_forever)
            worker.start()
            base=f'http://127.0.0.1:{http.server_port}/api/v1/washers'
            def get(path):
                return urlopen(Request(base+path,headers={'Authorization':'Bearer test'}),timeout=2)
            try:
                with self.assertRaises(HTTPError) as denied:
                    urlopen(base)
                self.assertEqual(denied.exception.code,401)
                with get('') as response:
                    self.assertEqual(json.load(response),[row])
                with get('/1') as response:
                    self.assertEqual(json.load(response),row)
                with self.assertRaises(HTTPError) as missing:
                    get('/2')
                self.assertEqual(missing.exception.code,404)
            finally:
                http.shutdown()
                worker.join()
import socket
import time
from unittest.mock import patch
from test_mqtt import receive_packet
from python.washer_service import mqtt_source


class MQTTService(unittest.TestCase):
    def test_headless_mqtt_reconnect_and_freshness(self):
        fleet=Fleet({1:23},5,150)
        topic=b'lab/washer'
        with socket.socket() as broker:
            broker.bind(('127.0.0.1',0))
            broker.listen()
            broker.settimeout(8)
            cfg=dict(MQTT_HOST='127.0.0.1',MQTT_PORT=broker.getsockname()[1],MQTT_USER='',MQTT_PASSWORD='',MQTT_TOPIC=topic.decode())
            with patch('python.washer_service.settings',return_value=cfg):
                client=mqtt_source(fleet)
            try:
                for n in (0,1):
                    sock,_=broker.accept()
                    with sock:
                        sock.settimeout(4)
                        self.assertEqual(receive_packet(sock)[0],16)
                        sock.sendall(bytes.fromhex('20020000'))
                        kind,sub=receive_packet(sock)
                        self.assertEqual(kind,0x82)
                        self.assertIn(topic,sub)
                        sock.sendall(bytes.fromhex('9003')+sub[:2]+bytes(1))
                        payload=frame(23,n)
                        body=len(topic).to_bytes(2,'big')+topic+payload
                        sock.sendall(bytes([48,len(body)%128+128,len(body)//128])+body)
                        limit=time.monotonic()+2
                        while time.monotonic()<limit and not fleet.snapshots(time.time())[0]['online']:
                            time.sleep(.01)
                        self.assertTrue(fleet.snapshots(time.time())[0]['online'])
                    limit=time.monotonic()+2
                    while time.monotonic()<limit and fleet.snapshots(time.time())[0]['online']:
                        time.sleep(.01)
                    self.assertFalse(fleet.snapshots(time.time())[0]['online'])
            finally:
                client.disconnect()
                client.loop_stop()

class RecordedCycles(unittest.TestCase):
    def test_packet_replay_both_cycles(self):
        for suffix,expected_start in [('eb024491f4',True),('2d3f72d857',False)]:
            with self.subTest(suffix=suffix):
                fleet=Fleet({1:66321211961860},5,150)
                machine=fleet.machines[66321211961860]
                cycles=set()
                notices=set()
                stages=set()
                gap_seen=False
                largest_silence=0
                previous_receipt=None
                for stamp,frame in replay_packets(Path('data/beko-800.zip' if expected_start else 'data/beko-1000.zip')):
                    if previous_receipt is not None:
                        largest_silence=max(largest_silence,stamp-previous_receipt)
                    previous_receipt=stamp
                    if machine.last and stamp-machine.last>10:
                        stale=machine.snapshot(stamp-.1)
                        self.assertEqual((stale['stage'],stale['online'],stale['rpm']),('unknown',False,None))
                        gap_seen=True
                    fleet.packet(frame.encode(),stamp)
                    p=machine.program
                    stages.add(p.stage)
                    if p.cycle:
                        cycles.add(p.cycle)
                    if p.due is not None:
                        notices.add(p.due)
                self.assertEqual(len(cycles),1)
                self.assertEqual(len(notices),1)
                self.assertEqual(p.stage,'completed')
                self.assertEqual('starting' in stages,expected_start)
                self.assertTrue(gap_seen)
                self.assertEqual(largest_silence>100,expected_start)
                self.assertLessEqual({'rinsing','spinning','completed'},stages)


