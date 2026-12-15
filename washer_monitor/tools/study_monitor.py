"""Retrospective replay and evidence tables. Run from repository root."""
import csv
import json
from datetime import datetime
from pathlib import Path
import numpy as np
from python.monitor import Fleet,replay_packets
from python.vibration import load_raw,power,table,N


def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def study(label,src,pred,out):
    reference=read(pred/'windows.csv')
    events=read(src/'events.csv')
    superseded={e['replaces_event_id'] for e in events}
    events=sorted((e for e in events if e['event_id'] not in superseded),key=lambda e:float(e['elapsed_s']))
    packets=read(src/'packets.csv')
    first=packets[0]
    origin=datetime.fromisoformat(first['received_utc']).timestamp()-float(first['receive_elapsed_s'])
    sensor=int(first['sensor_id'])
    fleet=Fleet({1:sensor},5,150)
    history=[]
    windows=[]
    prev=None
    def record(t,snap):
        nonlocal prev
        key=tuple(snap[k] for k in ('stage','status','online','data_quality','notification_due_at'))
        if key!=prev:
            history.append(dict(t=round(t-origin,4),**{k:snap[k] for k in ('stage','status','online','data_quality','notification_due_at')}))
            prev=key
    for received,frame in replay_packets(src):
        machine=fleet.machines[sensor]
        if machine.last and received-machine.last>5:
            record(machine.last+5.001,machine.snapshot(machine.last+5.001))
        rows=fleet.packet(frame.encode(),received)
        snap=machine.snapshot(received)
        record(received,snap)
        for t,r in rows:
            windows.append(dict(t=t-origin,valid=int(r['valid']),physical=r['state'],stage=snap['stage'],rpm=r.get('rpm')))
    table(out/f'windows-{label}.csv',windows)
    table(out/f'transitions-{label}.csv',history)
    i,us,t,axes,flags=load_raw(src)
    # Display actual raw readings as discrete points, retaining extrema per axis per second.
    groups=np.r_[0,np.flatnonzero(np.diff(np.floor(t)))+1,len(t)]
    raw=[]
    for a,b in zip(groups,groups[1:]):
        samples=axes[a:b]
        for j in np.unique(np.r_[0,np.argmin(samples,axis=0),np.argmax(samples,axis=0)]):
            raw.append([round(t[a+j],4),*np.round(samples[j],5)])
    fields=['decision_s','rms_g','rms_x_g','rms_y_g','rms_z_g','rpm','h1_hz','h2_hz','h3_hz']
    lines=[[round(float(r[k]),5) if r[k] else None for k in fields]+[r['state']] for r in reference]
    breaks=read(pred/'discontinuities.csv')
    gaps=[[float(r['left_s']),float(r['right_s'])] for r in breaks]
    manual=[[float(e['elapsed_s']),e['label'],e['comment']] for e in events]
    payload=dict(raw=raw,lines=lines,events=manual,gaps=gaps,history=history,spectrum='../'+pred.parent.name+'/prediction/spectrum.png')
    template=Path('tools/monitor_chart.html').read_text(encoding='utf8')
    (out/f'fsm-{label}.html').write_text(template.replace('/*DATA*/',json.dumps(payload,ensure_ascii=False).replace('<','\\u003c')).replace('@LABEL@',label),encoding='utf8')
    # Comparable observation-defined cohorts; omit windows straddling a boundary.
    rinse=min(float(e['elapsed_s']) for e in events if e['label']=='Полоскание')
    spin=min(float(e['elapsed_s']) for e in events if e['label']=='Начало отжима')
    wash=next((float(e['elapsed_s']) for e in events if e['label']=='Начало основной стирки'),float(t[0]))
    stats=[]
    psds=[]
    for cohort,a,b in [('washing',wash,rinse),('rinsing',rinse,spin),('spin_period',spin,float(t[-1]))]:
        rr=[r for r in reference if r['valid']=='1' and float(r['start_s'])>=a and float(r['end_s'])<=b]
        aggregate=np.zeros(N//2+1)
        hz=np.arange(N//2+1)*100/N
        for r in rr:
            idx=np.searchsorted(i,int(r['first_index']))
            df=float(r['rate_hz'])/N
            aggregate+=np.interp(hz,np.arange(len(hz))*df,power(axes[idx:idx+N]).sum(axis=1)/df)
        psds.extend(dict(cohort=cohort,hz=f,psd_g2_per_hz=v/len(rr)) for f,v in zip(hz,aggregate))
        for key in fields[1:]+['entropy','max_peak_hz']:
            v=[float(r[key]) for r in rr if r[key]]
            if v:
                stats.append(dict(cohort=cohort,feature=key,n=len(v),p10=np.percentile(v,10),median=np.median(v),p90=np.percentile(v,90)))
    table(out/f'cohorts-{label}.csv',stats)
    table(out/f'psd-{label}.csv',psds)
    print(label,[(r['t'],r['stage'],r['notification_due_at']) for j,r in enumerate(history) if r['stage']!='unknown' and (not j or history[j-1]['stage']!=r['stage'] or history[j-1]['notification_due_at']!=r['notification_due_at'])][-22:])


if __name__=='__main__':
    out=Path('results/prototype')
    out.mkdir(exist_ok=True)
    for label,record,folder in [('800','*eb024491f4','beko_800'),('1000','*2d3f72d857','beko_20261206')]:
        study(label,next(Path('experiments').glob(record)),Path('results')/folder/'prediction',out)
