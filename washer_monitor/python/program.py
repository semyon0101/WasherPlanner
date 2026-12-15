"""Causal program evidence on top of the frozen, per-window vibration tracker."""
from collections import deque
from uuid import uuid4

import numpy as np

from .vibration import N, HOP, Tracker, features


class Program:
    def __init__(self, notice_delay=150, saved=None):
        self.delay = notice_delay
        self.stage_origin_known = False
        self.stage = 'unknown'
        self.last = 'unknown'
        self.fresh_activity = False
        self.cycle = self.started = self.stage_time = self.due = None
        self.notified = self.final_spin = False
        self.history = deque(maxlen=90)
        self.since = {}
        self.rinse_seen = False
        self.physical = 'UNKNOWN'
        self.rpm = None
        self.active_cycle = False
        if saved:
            for key in ('last','cycle','started','notified','active_cycle'):
                setattr(self, key, saved[key])

    def durable(self):
        return {key:getattr(self,key) for key in ('last','cycle','started','notified','active_cycle')}

    def gap(self):
        self.stage = 'unknown'
        self.stage_time = self.due = self.rpm = None
        self.physical = 'UNKNOWN'
        self.history.clear()
        self.fresh_activity = False
        self.rinse_seen = False
        self.since.clear()
        self.final_spin = False

    def change(self, stage, now):
        if self.stage != stage:
            self.stage_origin_known = self.stage != 'unknown'
            self.stage = self.last = stage
            self.stage_time = now
            if stage != 'spinning':
                self.due = None

    def hold(self, key, condition, now, seconds):
        if not condition:
            self.since.pop(key, None)
            return False
        return now - self.since.setdefault(key, now) >= seconds

    def step(self, r, now):
        if not r['valid']:
            self.physical = 'UNKNOWN'
            self.rpm = None
            self.history.clear()
            self.since.clear()
            return
        self.physical, self.rpm = r['state'], r.get('rpm')
        active = self.physical == 'ACTIVE'
        rest = self.physical == 'REST'
        fast = self.physical == 'SPIN' and (self.rpm or 0) >= 500
        drain = active and r['rms_g'] > .01 and r['max_peak_hz'] < .5 and r['entropy'] < .65
        self.history.append(self.physical)
        steady = self.hold('speed',fast,now,15)
        quiet = self.hold('quiet',rest,now,60)
        motion = self.hold('motion',active,now,10)
        boundary = self.hold('drain',drain,now,10)
        agitation = self.history.count('ACTIVE') >= 12 and self.history.count('REST') >= 4
        starts = sum(a == 'REST' and b == 'ACTIVE' for a,b in zip(self.history,list(self.history)[1:]))
        alternating = agitation and starts >= 2
        if motion or steady or agitation:
            self.fresh_activity = True
        if self.stage == 'unknown' and self.active_cycle and self.hold('recovery_rest',rest,now,300):
            self.active_cycle = self.fresh_activity = False
        if self.stage == 'unknown' and not self.active_cycle and quiet:
            self.change('idle', now)
            self.cycle = self.started = self.stage_time = None
        if not self.active_cycle and (steady or motion or agitation):
            observed = self.stage in ('idle','completed')
            self.cycle = uuid4().hex
            self.started = now if observed else None
            self.active_cycle = True
            self.notified = self.final_spin = False
            if observed:
                self.rinse_seen = False
                self.change('starting',now)
                self.history.clear()
        if self.stage == 'starting' and self.hold('cancel_start',rest,now,90):
            self.change('idle',now)
            self.active_cycle = self.fresh_activity = False
            self.cycle = self.started = None
            self.history.clear()
        if not self.active_cycle:
            return
        if steady:
            if self.stage != 'spinning':
                self.history.clear()
            self.change('spinning',now)
        # A longer uninterrupted fast bout qualifies the one-shot notification.
        if self.stage == 'spinning' and self.hold('long_spin',fast,now,40):
            self.final_spin = True
            if self.rinse_seen and not self.notified and now >= self.stage_time + self.delay:
                self.due = now
                self.notified = True
        if self.stage == 'spinning':
            if self.final_spin and quiet:
                self.active_cycle = False
                self.change('completed',now)
                self.history.clear()
            elif alternating and not fast:
                self.final_spin = False
                self.change('rinsing',now)

        elif boundary:
            self.rinse_seen = True
            self.change('rinsing',now)
        elif self.stage == 'starting' and alternating and self.history:
            self.change('washing',now)
        # Mid-cycle agitation alone cannot identify wash versus rinse.


class Stream:
    def __init__(self, program):
        self.program = program
        self.tracker = Tracker()
        self.buffer = deque(maxlen=N)
        self.origin = self.previous = None

    def reset(self):
        self.buffer.clear()
        self.origin = self.previous = None
        self.tracker = Tracker()
        self.program.gap()

    def sample(self, index, us, xyz, flag, now):
        if self.origin is None:
            self.origin = index
        if self.previous is not None and index <= self.previous:
            return None
        if self.previous is not None and index != self.previous + 1:
            self.buffer.clear()
            self.tracker = Tracker()
            self.program.since.clear()
            self.program.history.clear()
        self.previous = index
        self.buffer.append((us, xyz, flag))
        if (index-self.origin-N+1) % HOP or index-self.origin < N-1:
            return None
        times, axes, flags = zip(*self.buffer)
        valid = len(times)==N and not any(flags) and np.all(abs(np.diff(times)-10000)<=2000) and np.isfinite(axes).all()
        row = dict(valid=bool(valid))
        if valid:
            row.update(features(np.asarray(axes),(N-1)*1e6/(times[-1]-times[0]))[0])
        row.update(self.tracker.step(row))
        self.program.step(row,now)
        return row







