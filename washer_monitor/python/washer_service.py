"""Run with python -m python.washer_service [--mock | --replay PATH]."""
import argparse
import hmac
import json
import logging
import math
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlsplit

from .config import settings
from .monitor import Fleet, iso, replay_packets


def handler(snapshots, token, poll):
    class API(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path.rstrip('/')
            status = 200
            if token and not hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+token).encode()):
                status,body = 401,{'error':'unauthorized'}
            elif path == '/api/v1/washers':
                body = snapshots()
            else:
                body = next((r for r in snapshots() if path == '/api/v1/washers/'+str(r['washer_id'])),None)
                if body is None:
                    status,body = 404,{'error':'not_found'}
            raw = json.dumps(body,allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Poll-Interval',str(poll))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, fmt, *args):
            pass
    return API


def mqtt_source(fleet, recorder=None):
    import paho.mqtt.client as mqtt
    cfg = settings(os.getenv('WASHER_MQTT_CONFIG','.env'))
    topic = cfg['MQTT_TOPIC']
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.username_pw_set(cfg['MQTT_USER'],cfg['MQTT_PASSWORD'])
    if os.getenv('WASHER_MQTT_TLS')=='1':
        c.tls_set()
    def connected(client,userdata,flags,reason,properties):
        logging.info('MQTT connect %s',reason)
        if reason == 0:
            client.subscribe(topic)
            if recorder:
                client.subscribe(topic+'/gateway')
                recorder.diagnostic('transport','connected')
    def disconnected(client,userdata,flags,reason,properties):
        logging.warning('MQTT disconnect %s',reason)
        fleet.disconnect()
        if recorder:
            recorder.diagnostic('transport','disconnect '+str(reason))
    def message(client,userdata,msg):
        if msg.retain:
            return
        try:
            received = time.time()
            if msg.topic == topic:
                fleet.packet(msg.payload,received)
                if recorder:
                    recorder.ingest(msg.payload,recorder.elapsed(),iso(received))
            elif recorder:
                recorder.diagnostic('gateway',msg.payload[:2048].decode('utf8','replace'))
        except ValueError as exc:
            logging.warning('invalid packet: %s',exc)
    c.on_connect,c.on_disconnect,c.on_message = connected,disconnected,message
    c.reconnect_delay_set(1,30)
    c.connect_async(cfg['MQTT_HOST'],int(cfg['MQTT_PORT']))
    c.loop_start()
    return c


def mock_states(mapping, now, start):
    rows = []
    for washer,sensor in mapping.items():
        age = int(now-start)
        turn,sec = divmod(age,80)
        stage = ('idle','starting','washing','unknown','rinsing','spinning','spinning','completed')[sec//10]
        rows.append(dict(washer_id=washer,sensor_id=str(sensor),cycle_id=None if stage=='idle' else f'mock-{washer}-{turn}',
                         status=stage if stage in ('idle','completed','unknown') else 'working',stage=stage,
                         online=stage!='unknown',rpm=810 if stage=='spinning' else None,confidence=None,
                         cycle_started_at=None if stage=='idle' else iso(start+turn*80+10),
                         stage_started_at=None if stage=='unknown' else iso(start+turn*80+(50 if stage=='spinning' else sec//10*10)),
                         last_update=iso(start+turn*80+29 if stage=='unknown' else now),last_known_stage='washing' if stage=='unknown' else stage,
                         data_quality='offline' if stage=='unknown' else 'valid',notification_due_at=iso(start+turn*80+60) if 60<=sec<70 else None))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--mock',action='store_true')
    source.add_argument('--replay',type=Path)
    parser.add_argument('--record',type=Path,help='optional field session output root')
    parser.add_argument('--speed',type=float,default=1)
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=8080)
    parser.add_argument('--map',default='1=66321211961860',help='washer=sensor pairs separated by commas')
    parser.add_argument('--timeout',type=float,default=5)
    parser.add_argument('--update',type=float,default=1)
    parser.add_argument('--poll',type=float,default=5)
    parser.add_argument('--notice-delay',type=float,default=150)
    parser.add_argument('--data-dir',type=Path,default=Path('runtime'))
    args = parser.parse_args()
    if args.record and (args.mock or args.replay):
        parser.error('--record requires live MQTT')
    pairs = [tuple(map(int,item.split('='))) for item in args.map.split(',')]
    mapping = dict(pairs)
    if len(mapping)!=len(pairs) or len(set(mapping.values()))!=len(mapping) or any(w<=0 or s<0 for w,s in pairs):
        parser.error('washer and sensor IDs must be unique')
    if any(not math.isfinite(x) or x<=0 for x in (args.speed,args.timeout,args.update,args.poll,args.notice_delay)):
        parser.error('intervals must be positive')
    token = os.environ.get('WASHER_API_TOKEN')
    if args.host not in ('127.0.0.1','::1','localhost') and not token:
        parser.error('set WASHER_API_TOKEN before binding externally')
    args.data_dir.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[
        logging.StreamHandler(),RotatingFileHandler(args.data_dir/'monitor.log',maxBytes=2_000_000,backupCount=3,encoding='utf8')])
    fleet = Fleet(mapping,args.timeout,args.notice_delay,None if args.mock or args.replay else args.data_dir/'state.json')
    start = time.time()
    stop = threading.Event()
    replay_clock = [None,None]
    def now():
        if replay_clock[0] is not None:
            return replay_clock[0]+(time.monotonic()-replay_clock[1])*args.speed
        return time.time()
    def playback():
        try:
            for t,frame in replay_packets(args.replay):
                if replay_clock[0] is None:
                    replay_clock[:] = [t,time.monotonic()]
                if stop.wait(max(0,(t-now())/args.speed)):
                    break
                fleet.packet(frame.encode(),t)
        except Exception:
            logging.exception('replay failed')
        finally:
            logging.info('replay finished')
    cache = [-float('inf'),[]]
    cache_lock = threading.Lock()
    def snapshots():
        with cache_lock:
            t = now()
            current = mock_states(mapping,t,start) if args.mock else fleet.snapshots(t)
            # Freshness and invalid windows take effect on every request.
            if t-cache[0]>=args.update or [(r['online'],r['data_quality']) for r in current]!=[(r['online'],r['data_quality']) for r in cache[1]]:
                cache[:] = [t,current]
            return cache[1]
    server = ThreadingHTTPServer((args.host,args.port),handler(snapshots,token,args.poll))
    client = recorder = None
    publishers = []
    try:
        if args.replay:
            threading.Thread(target=playback,daemon=True).start()
        elif not args.mock:
            if args.record:
                from .recorder import Session
                recorder = Session(args.record,{'machine_map':mapping})
                logging.info('field recording %s',recorder.path)
            client = mqtt_source(fleet,recorder)
            from .backend import workers
            for worker in workers(fleet, stop):
                worker.start()
                publishers.append(worker)
        logging.info('API listening on %s:%d',args.host,args.port)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        if client:
            client.disconnect()
            client.loop_stop()
        if recorder:
            recorder.close()
        deadline = time.monotonic() + 4
        for worker in publishers:
            worker.join(max(0, deadline - time.monotonic()))
            if worker.is_alive():
                logging.warning('%s still finishing HTTP at shutdown', worker.name)


if __name__ == '__main__':
    main()

