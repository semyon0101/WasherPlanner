"""Poll the monitor and persist one notification intent per washer/cycle. No Telegram credentials."""
import argparse
import json
import os
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def list_washers(base, token=None):
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    request = Request(base.rstrip('/') + '/api/v1/washers', headers=headers)
    with urlopen(request, timeout=3) as response:
        rows = json.load(response)
        if not isinstance(rows, list):
            raise ValueError('Expected an array of washers')
        return rows, float(response.headers.get('X-Poll-Interval', '5'))


def enqueue(db, row):
    if not (row['online'] is True and row.get('data_quality') == 'valid'
            and row['status'] == 'working' and row['stage'] == 'spinning'
            and row.get('cycle_id') and row.get('notification_due_at')):
        return False
    with db:
        cursor = db.execute("""
            INSERT INTO outbox (washer_id, cycle_id, kind, due_at)
            VALUES (?, ?, 'next_user', ?)
            ON CONFLICT(washer_id, cycle_id, kind) DO NOTHING
        """, (row['washer_id'], row['cycle_id'], row['notification_due_at']))
        return cursor.rowcount == 1


def open_outbox(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS outbox (
        washer_id INTEGER NOT NULL, cycle_id TEXT NOT NULL, kind TEXT NOT NULL,
        due_at TEXT NOT NULL, PRIMARY KEY (washer_id, cycle_id, kind)
    )""")
    return db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://127.0.0.1:8081')
    parser.add_argument('--db', default='demo-outbox.sqlite')
    parser.add_argument('--interval', type=float, help='wall-clock seconds; useful for accelerated replay')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if args.interval is not None and not 0 < args.interval <= 3600:
        parser.error('interval must be in (0, 3600]')
    db = open_outbox(args.db)
    try:
        while True:
            poll = 5
            try:
                rows, poll = list_washers(args.base, os.getenv('WASHER_API_TOKEN'))
                for row in rows:
                    print(row['washer_id'], row['status'], row['stage'], row['online'], row.get('data_quality'), flush=True)
                    if enqueue(db, row):
                        print('Queued next_user', row['washer_id'], row['cycle_id'], flush=True)
            except HTTPError as exc:
                print(f'API unavailable: HTTP {exc.code}', flush=True)
                if exc.code in (401, 403, 404) or args.once:
                    raise SystemExit(1)
            except (URLError, OSError, ValueError) as exc:
                print(f'API unavailable: {type(exc).__name__}', flush=True)
                if args.once:
                    raise SystemExit(1)
            if args.once:
                break
            time.sleep(args.interval or max(.1, poll))
    except KeyboardInterrupt:
        pass
    finally:
        db.close()


if __name__ == '__main__':
    main()
