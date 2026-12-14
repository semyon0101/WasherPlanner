"""WL v2 packet ingestion, state snapshots and a replay adapter."""
import csv
import itertools
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from .acquisition import Clock, Sequence
from .program import Program, Stream
from .protocol import Frame, LSB_PER_G, decode
from .vibration import member


def iso(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z') if t is not None else None


class Machine:
    def __init__(self, washer, sensor, timeout, delay, saved):
        self.washer, self.sensor, self.timeout = washer,sensor,timeout
        self.program = Program(delay,saved.get('program'))
        self.stream = Stream(self.program)
        same = saved.get('sensor') == sensor
        self.boot = saved.get('boot') if same else None
        self.retired = set(saved.get('retired',[])) if same else set()
        self.last_index = saved.get('last_index',-1) if same else -1
        self.counters = None
        self.clock = None
        if same and saved.get('clock_offset') is not None:
            self.clock = Clock(saved['clock_offset'],0)
        self.seq = Sequence()
        self.last = self.good = None
        self.quality = 'waiting'
        self.connected = False

    def save(self):
        return dict(clock_offset=self.clock.offset if self.clock else None,sensor=self.sensor,program=self.program.durable(),boot=self.boot,retired=sorted(self.retired),last_index=self.last_index)

    def offline(self):
        self.connected = False
        self.quality = 'offline'
        self.stream.reset()

    def ingest(self, f, received):
        if f.boot in self.retired:
            return []
        if f.boot != self.boot:
            if self.boot is not None:
                self.retired.add(self.boot)
            self.counters = None
            self.boot = f.boot
            self.clock = None
            self.seq = Sequence()
            self.last_index = -1
            self.offline()
        if f.index <= self.last_index:
            return []
        last_us = f.us + sum(s[0] for s in f.samples)
        if self.clock is None:
            self.clock = Clock(received,last_us)
        # Lower envelope compensates clock drift towards the host; buffered
        # frames cannot advance the measurement clock to receipt time.
        self.clock.offset = min(self.clock.offset,received-last_us/1e6)
        stamp = self.clock.elapsed(last_us)
        if received-stamp > self.timeout:
            return []
        status, missing = self.seq.observe(f.seq)
        if status in ('late','duplicate'):
            return []
        counters = (f.errors,f.missed,f.dropped)
        if self.counters is not None and counters != self.counters:
            delta = tuple((n-o) & 0xffffffff for n,o in zip(counters,self.counters))
            logging.info('washer=%d i2c_errors=%d missed_sensor_slots=%d sensor_queue_drops=%d',self.washer,*delta)
        self.counters = counters
        if self.last is not None and stamp-self.last > self.timeout:
            self.offline()
        if self.last_index >= 0 and f.index != self.last_index+1:
            self.quality = 'gap'
            self.program.physical = 'UNKNOWN'
            self.program.rpm = None
            logging.info('washer=%s missing_slots=%d missing_packets=%d',self.washer,f.index-self.last_index-1,missing)
        if not self.connected:
            self.quality = 'waiting'
        if self.good is not None and stamp-self.good > max(15,self.timeout) and self.quality != 'valid':
            self.program.gap()
        self.connected = True
        self.last = stamp
        self.last_index = f.index + len(f.samples)-1
        rows = []
        us = f.us
        for offset,(dt,x,y,z) in enumerate(f.samples):
            us += dt
            xyz = (x,y,z)
            clipped = any(v in (-32768,32767) for v in xyz)
            if clipped:
                self.quality = 'invalid'
            t = self.clock.elapsed(us)
            row = self.stream.sample(f.index+offset,us,tuple(v/LSB_PER_G[f.scale] for v in xyz),clipped,t)
            if row:
                self.quality = 'valid' if row['valid'] else 'invalid'
                rows.append((t,row))
        if self.quality == 'valid':
            self.good = stamp
        return rows

    def snapshot(self, now):
        online = self.connected and self.last is not None and 0 <= now-self.last <= self.timeout
        known = online and self.quality == 'valid'
        p = self.program
        stage = p.stage if known else 'unknown'
        status = stage if stage in ('completed','idle') else 'working' if known and p.active_cycle and p.fresh_activity else 'unknown'
        return dict(washer_id=self.washer,sensor_id=str(self.sensor),cycle_id=p.cycle,status=status,stage=stage,
                    online=online,rpm=p.rpm if known else None,confidence=None,cycle_started_at=iso(p.started),
                    stage_started_at=iso(p.stage_time) if stage!='unknown' and p.stage_origin_known else None,last_update=iso(self.good),
                    last_known_stage=p.last,data_quality=self.quality if online else 'offline',
                    notification_due_at=iso(p.due) if stage=='spinning' else None)


class Fleet:
    def __init__(self,mapping,timeout,delay,state=None):
        self.lock = RLock()
        self.state = Path(state) if state else None
        saved = json.loads(self.state.read_text(encoding='utf8')) if self.state and self.state.exists() else {}
        self.machines = {s:Machine(w,s,timeout,delay,saved.get(str(w),{})) for w,s in mapping.items()}

    def packet(self,payload,received):
        f = decode(payload)
        with self.lock:
            m = self.machines.get(f.sensor)
            if m is None:
                return []
            before = (m.program.durable(),m.boot)
            rows = m.ingest(f,received)
            if before != (m.program.durable(),m.boot):
                logging.info('washer=%d stage=%s cycle=%s',m.washer,m.program.stage,m.program.cycle)
                if self.state:
                    data = {str(v.washer):v.save() for v in self.machines.values()}
                    tmp = self.state.with_suffix('.tmp')
                    tmp.write_text(json.dumps(data),encoding='utf8')
                    tmp.replace(self.state)
            return rows

    def disconnect(self):
        with self.lock:
            for m in self.machines.values():
                m.offline()

    def snapshots(self,now):
        with self.lock:
            return [m.snapshot(now) for m in self.machines.values()]


def replay_packets(source):
    """Regroup recorded WL samples; retain arrival times, discontinuities and range."""
    with member(source,'raw_data.csv') as samples, member(source,'packets.csv') as packets:
        groups = itertools.groupby(csv.DictReader(samples),lambda r:(r['sensor_id'],r['boot_id'],r['packet_id']))
        for packet in csv.DictReader(packets):
            if packet['status']=='duplicate':
                continue
            key,group = next(groups)
            rows = list(group)
            if key != tuple(packet[k] for k in ('sensor_id','boot_id','packet_id')) or len(rows)!=int(packet['count']):
                raise ValueError('raw/packets mismatch')
            us = int(packet['device_us'])
            data = []
            for r in rows:
                t = int(r['device_timestamp_us'])
                data.append((t-us,*(int(r[k+'_raw']) for k in ('ax','ay','az'))))
                us = t
            frame = Frame((2,4,8,16).index(int(packet['range_g'])),3,*map(int,key),int(packet['first_index']),
                          int(packet['device_us']),int(packet['missed_slots']),int(packet['i2c_errors']),int(packet['queue_drops']),tuple(data))
            yield datetime.fromisoformat(packet['received_utc']).timestamp(),frame
        if next(groups,None) is not None:
            raise ValueError('trailing raw rows')





