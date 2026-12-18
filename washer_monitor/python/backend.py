"""Optional live delivery of Fleet snapshots to WasherPlanner."""
import http.client
import json
import logging
import math
import os
import re
import threading
import time
from datetime import datetime
from urllib.parse import urlsplit


def operating_status(row):
    if not row['online'] or row['data_quality'] != 'valid' or not row['last_update']:
        return None
    status, stage = row['status'], row['stage']
    if status == stage and status in ('idle', 'completed'):
        return status
    if status == 'working':
        if stage == 'unknown':
            return 'working_unknown'
        if stage in ('starting', 'washing', 'rinsing', 'spinning'):
            return stage
    return None


class Endpoint:
    def __init__(self, url, key, timeout):
        origin = urlsplit(url)
        local = origin.scheme == 'http' and origin.hostname in ('127.0.0.1', '::1')
        if (not origin.hostname or origin.username is not None or origin.path not in ('', '/')
                or origin.query or origin.fragment or origin.port == 0
                or (origin.scheme != 'https' and not local)):
            raise ValueError('expected HTTPS origin')
        if not re.fullmatch(r'[!-~]+', key) or not 0 < timeout <= 30:
            raise ValueError('invalid key or timeout')
        self.connection = http.client.HTTPConnection if local else http.client.HTTPSConnection
        self.host, self.port = origin.hostname, origin.port
        self.key, self.timeout = key, timeout

    def post(self, device, status, stamp):
        conn = self.connection(self.host, self.port, timeout=self.timeout)
        try:
            body = json.dumps(dict(operating_status=status, measured_at=stamp))
            conn.request('POST', f'/api/v1/sensors/{device}/readings', body,
                         {'Content-Type': 'application/json', 'X-ESP-Api-Key': self.key})
            with conn.getresponse() as response:
                return response.status
        finally:
            conn.close()


class Sender:
    """One writer per device. No backlog, even during long outages."""
    def __init__(self, endpoint, device, heartbeat):
        self.endpoint, self.device, self.heartbeat = endpoint, device, heartbeat
        self.last_status = None
        self.sent_at = self.latest = -math.inf
        self.retry_at = self.failures = 0
        self.disabled = False

    def tick(self, row, clock=time.monotonic):
        status = operating_status(row)
        if not status:
            self.last_status = None
            return
        stamp = row['last_update']
        measured = datetime.fromisoformat(stamp).timestamp()
        if self.disabled or measured < self.latest or measured <= self.sent_at:
            return
        self.latest = measured
        if clock() < self.retry_at:
            return
        if self.failures:
            reason = 'retry'
        elif self.last_status is None:
            reason = 'first/recovered'
        elif status != self.last_status:
            reason = 'change'
        elif measured - self.sent_at >= self.heartbeat:
            reason = 'heartbeat'
        else:
            return
        try:
            code = self.endpoint.post(self.device, status, stamp)
        except (OSError, http.client.HTTPException) as exc:
            code = 0
            error = type(exc).__name__
        else:
            error = f'HTTP {code}'
        washer = row['washer_id']
        if code == 204:
            self.last_status, self.sent_at = status, measured
            self.failures = self.retry_at = 0
            logging.info('washer=%s POST %s %s 204', washer, status, reason)
        elif code in (0, 408, 429) or 500 <= code < 600:
            self.failures += 1
            delay = (1, 3, 10, 30)[min(self.failures, 4)-1]
            self.retry_at = clock() + delay
            if self.failures >= 4:
                # Exhausted the initial attempt and three retries. Require newer data.
                self.sent_at = measured
            logging.warning('washer=%s POST %s, backoff %ss', washer, error, delay)
        else:
            self.disabled = True
            logging.error('washer=%s POST %s, delivery disabled until restart', washer, error)
        return reason, code

    def run(self, fleet, machine, stop):
        while not stop.is_set() and not self.disabled:
            with fleet.lock:
                row = machine.snapshot(time.time())
            if not stop.is_set():
                self.tick(row)
            stop.wait(.25)


def workers(fleet, stop, env=None):
    env = os.environ if env is None else env
    if env.get('WASHER_BACKEND_ENABLED', '0') != '1':
        return []
    try:
        heartbeat = float(env.get('WASHER_BACKEND_HEARTBEAT', '60'))
        if not math.isfinite(heartbeat) or heartbeat < 1:
            raise ValueError
        endpoint = Endpoint(env['WASHER_BACKEND_URL'], env['WASHER_BACKEND_KEY'],
                            float(env.get('WASHER_BACKEND_TIMEOUT', '3')))
        machines = {m.washer: m for m in fleet.machines.values()}
        threads = []
        seen = set()
        for pair in env['WASHER_BACKEND_DEVICES'].split(','):
            washer, device = pair.strip().lower().split('=')
            machine = machines[int(washer)]
            # ESP.getEfuseMac writes the six MAC bytes into a little-endian uint64.
            if (machine.sensor <= 0 or device != machine.sensor.to_bytes(6, 'little').hex()
                    or device in seen):
                raise ValueError
            seen.add(device)
            sender = Sender(endpoint, device, heartbeat)
            threads.append(threading.Thread(target=sender.run, args=(fleet, machine, stop),
                                            name=f'backend-{washer}', daemon=True))
        return threads
    except (ValueError, KeyError, OverflowError):
        logging.error('POST disabled: check WASHER_BACKEND_* and --map (sensor MAC)')
        return []
