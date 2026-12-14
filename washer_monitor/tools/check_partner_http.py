"""Exercise the unpacked partner distribution over loopback HTTP; capture real examples."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

def run(kit,mode,capture):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    token=secrets.token_urlsafe(24)
    args=['--mock'] if mode=='mock' else ['--replay',f'data/beko-{mode}.zip','--speed','35']
    env=dict(os.environ,WASHER_API_TOKEN=token,PYTHONDONTWRITEBYTECODE='1')
    exe=sys.executable
    if os.name=='nt':
        exe=str(Path(sys.base_prefix)/'python.exe')
        env['PYTHONPATH']=str(Path(sys.prefix)/'Lib/site-packages')
    schema=json.loads((kit/'docs/openapi.json').read_bytes())['components']['schemas']['Washer']
    with tempfile.TemporaryDirectory() as work:
        proc=subprocess.Popen([exe,'-m','python.washer_service',*args,'--port',str(port),'--data-dir',work],cwd=kit,env=env,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stderr=subprocess.DEVNULL)
        url=f'http://127.0.0.1:{port}/api/v1/washers'
        def get(suffix='',auth=True):
            req=Request(url+suffix,headers={'Authorization':'Bearer '+token} if auth else {})
            with urlopen(req,timeout=2) as res:
                assert res.headers['Cache-Control']=='no-store' and float(res.headers['X-Poll-Interval'])==5
                return json.load(res)
        try:
            until=time.monotonic()+12
            while True:
                try:
                    listing=get()
                    break
                except URLError:
                    if proc.poll() is not None or time.monotonic()>until: raise
                    time.sleep(.1)
            assert len(listing)==1 and listing[0]['washer_id']==1
            for suffix,auth,code in [('',False,401),('/99',True,404)]:
                try:
                    get(suffix,auth)
                    raise AssertionError('missing HTTP error')
                except HTTPError as exc:
                    assert exc.code==code and json.load(exc)['error']=={401:'unauthorized',404:'not_found'}[code]
            seen={}
            until=time.monotonic()+(90 if mode=='mock' else 158)
            while time.monotonic()<until:
                row=get('/1')
                assert set(schema['required'])<=row.keys()
                for key,prop in schema['properties'].items():
                    val=row[key]
                    if 'enum' in prop: assert val in prop['enum']
                    if 'type' in prop:
                        typ='null' if val is None else {str:'string',bool:'boolean',int:'integer',float:'number'}[type(val)]
                        types=prop['type'] if isinstance(prop['type'],list) else [prop['type']]
                        assert typ in types or typ=='integer' and 'number' in types
                    if prop.get('format')=='date-time' and val:
                        from datetime import datetime
                        assert val.endswith('Z') and datetime.fromisoformat(val).utcoffset().total_seconds()==0
                seen.setdefault(row['stage'],row)
                if row['status']=='working' and row['stage']=='unknown':seen.setdefault('working_unknown',row)
                if not row['online'] and row['cycle_id']:seen.setdefault('offline_in_cycle',row)
                if row['notification_due_at']:seen.setdefault('notification_ready',row)
                if 'completed' in seen and (mode=='mock' or not row['online']):
                    break
                time.sleep(.08 if mode!='mock' else .25)
            required={'rinsing','spinning','completed','notification_ready','offline_in_cycle'}
            if mode!='1000':required.update(('starting','washing','idle','unknown'))
            else:required.add('working_unknown')
            assert required<=seen.keys(),(mode,required-seen.keys())
            if capture:
                (kit/'examples'/f'{mode}.json').write_text(json.dumps(seen,indent=2)+'\n',encoding='utf8')
            return mode,sorted(seen)
        finally:
            proc.terminate()
            proc.wait(8)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('kit',type=Path)
    p.add_argument('--capture',action='store_true')
    a=p.parse_args()
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        futures=[pool.submit(run,a.kit.resolve(),m,a.capture) for m in ['800','1000','mock']]
        for f in futures:print(f.result())
