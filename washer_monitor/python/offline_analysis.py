"""Reanalyse a saved experiment. All derived output lives under plots/."""
import argparse
import bisect
import csv
import json
import warnings
import hashlib
from array import array
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .signal_processing import analyze,BANDS
from .recorder import save_json

def records(path,required=()):
    """Recover complete CSV records after a crash; never rewrite the input."""
    report=path.parent/"report.json"
    recover=not report.exists() or json.loads(report.read_text(encoding="utf-8")).get("status")=="failed"
    with path.open("rb") as handle:
        truncated=False
        def lines():
            nonlocal truncated
            for line in handle:
                if not line.endswith(b"\n"):
                    if not recover:raise ValueError(f"Incomplete final row in {path.name}")
                    truncated=True
                    warnings.warn(f"{path.name}: ignored incomplete final record")
                    return
                yield line.decode("utf-8-sig")
        reader=csv.DictReader(lines(),strict=True)
        headers=reader.fieldnames or []
        if not headers or set(required)-set(headers) or len(headers)!=len(set(headers)):
            raise ValueError(f"{path.name}: missing or ambiguous CSV header")
        try:
            for row in reader:
                if None in row or None in row.values():raise ValueError(f"{path.name}, malformed row {reader.line_num}")
                yield row
        except csv.Error as exc:
            if not (recover and (truncated or str(exc)=="unexpected end of data")):raise
            warnings.warn(f"{path.name}: ignored incomplete quoted record")

def effective_events(path):
    rows=list(records(path,("event_id","replaces_event_id","elapsed_s","label","event_type","confidence")))
    roots={}
    current={}
    for row in rows:
        ident=row["event_id"]
        roots[ident]=roots.get(row["replaces_event_id"],ident)
        current[roots[ident]]=row
    return sorted(current.values(),key=lambda r:float(r["elapsed_s"]))

def analyze_folder(path,size=512,hop=100,window="hann",bands=BANDS,combine="rss",label_margin=0):
    if size<4 or size & (size-1) or not 1<=hop<=size:raise ValueError("Invalid window or hop")
    path=Path(path)
    for name in ("metadata.json","raw_data.csv","features.csv","events.csv","packets.csv","diagnostics.csv"):
        if not (path/name).is_file():raise ValueError("Missing "+name)
    meta=json.loads((path/"metadata.json").read_text(encoding="utf-8"))
    events=effective_events(path/"events.csv")
    states=[r for r in events if r["event_type"] in ("state","uncertain")]
    boundaries=[float(r["elapsed_s"]) for r in states]
    data=defaultdict(lambda:[array("Q"),array("Q")]+[array("d") for _ in range(4)]+[array("B")])
    for r in records(path/"raw_data.csv",("experiment_id","sensor_id","boot_id","sample_index","device_timestamp_us","elapsed_s","ax_g","ay_g","az_g","quality_flags")):
        if r["experiment_id"]!=meta["experiment_id"]:raise ValueError("raw_data.csv: experiment_id mismatch")
        columns=data[r["sensor_id"],r["boot_id"]]
        for column,name in zip(columns,("sample_index","device_timestamp_us","elapsed_s","ax_g","ay_g","az_g")):
            column.append(int(r[name]) if column.typecode=="Q" else float(r[name]))
        columns[-1].append("clip_" in r["quality_flags"])
    packets=defaultdict(list)
    for r in records(path/"packets.csv",("sensor_id","boot_id","first_index","status","missing_packets","receive_elapsed_s","arrival_residual_s")):
        packets[r["sensor_id"],r["boot_id"]].append(r)
    for r in records(path/"features.csv",("sensor_id","boot_id","first_index","valid_window","window_start_s","window_end_s")):
        if (r["sensor_id"],r["boot_id"]) not in packets or r["valid_window"] not in ("0","1"):
            raise ValueError("features.csv: unknown stream or invalid validity flag")
    for r in records(path/"diagnostics.csv",("elapsed_s","code","detail")):float(r["elapsed_s"])
    results=[]
    for key,rows in data.items():
        tag=f"{key[0]}_{key[1]}_{size}_{hop}_{window}"
        config_key=json.dumps([bands,combine,label_margin],sort_keys=True)
        tag+="_"+hashlib.sha256(config_key.encode()).hexdigest()[:8]
        folder=path/"plots"/tag
        folder.mkdir(exist_ok=True,parents=True)
        order=np.argsort(rows[0],kind="stable")
        indices,us,ts,*axes,clipped=[np.asarray(col)[order] for col in rows]
        axes=np.asarray(axes).T
        del rows
        di=np.diff(indices);dt=np.diff(us.astype(np.int64))
        pk=packets[key]
        anchors={}
        for packet in pk:
            if packet["status"] in ("late","duplicate"):continue
            # Last read = arrival time - online offset - observed transport residual.
            offset=ts[0]-us[0]/1e6
            arrival=float(packet["receive_elapsed_s"])
            last=arrival-offset-float(packet["arrival_residual_s"])
            block=int(last//60)
            pair=(arrival-last,last)
            if block not in anchors or pair<anchors[block]:anchors[block]=pair
        knots=sorted((device,off) for off,device in anchors.values())
        if knots:
            device,off=zip(*knots)
            ts=us/1e6+np.interp(us/1e6,device,off)
        quality={"duplicate_indices":int(sum(di==0)),"missing_slots":int((di[di>1]-1).sum()),
                 "clock_anchors_device_s_offset_s":knots,"absolute_alignment_bound_s":None,
                 "session_finalized":(path/"report.json").is_file() and json.loads((path/"report.json").read_text(encoding="utf-8")).get("status","complete")=="complete",
                 "nonpositive_intervals":int(sum(dt<=0)),"clock_alignment":"minimum arrival offset per 60 s block, interpolated",
                 "source":meta["source"],"valid_windows":0,"excluded_windows":0}
        intervals=dt[(di==1)&(dt>0)]
        if len(intervals):
            quality.update(rate_hz=1e6/float(np.mean(intervals)),interval_quantiles_us=np.quantile(intervals,[0,.5,.95,.99,1]).tolist())
        times=[]; features=[]; ps=[];labels=[]
        interpolation_indices=indices.astype(float)
        for first in range(int(indices[0]),int(indices[-1])-size+2,hop):
            start,end=np.searchsorted(indices,np.asarray([first,first+size],dtype=indices.dtype))
            end-=1
            t0,t1=np.interp([first,first+size-1],interpolation_indices,ts)
            times.append((t0+t1)/2)
            if end-start+1!=size or clipped[start:end+1].any() or np.any(di[start:end]!=1) or np.any(abs(dt[start:end]-10000)>2000):
                quality["excluded_windows"]+=1;features.append({});labels.append("");continue
            rate=(size-1)*1e6/(us[end]-us[start])
            feat,bins,amps=analyze(axes[start:end+1],rate,window,bands,combine)
            features.append(feat);quality["valid_windows"]+=1
            total=np.linalg.norm(amps,axis=0) if combine=="rss" else np.max(amps,axis=0)
            grid=np.arange(size//2+1)*100/size
            ps.append(np.interp(grid,bins,total,right=np.nan))
            which=bisect.bisect_right(boundaries,t0-label_margin)-1
            label=""
            if which>=0 and (which+1==len(states) or boundaries[which+1]>t1+label_margin):
                state=states[which]
                if state["confidence"]!="low" and state["event_type"]=="state":label=state["label"]
            labels.append(label)
        def save(fig,name):
            fig.tight_layout()
            fig.savefig(folder/(name+".png"),dpi=180)
            fig.savefig(folder/(name+".pdf"))
            plt.close(fig)
        def annotate(ax):
            for r in events:
                at=float(r["elapsed_s"])
                if ts[0]<=at<=ts[-1]:ax.axvline(at,color="grey",alpha=.35,lw=.7)
            for i,r in enumerate(states):
                a=max(ts[0],boundaries[i]);b=min(ts[-1],boundaries[i+1] if i+1<len(states) else ts[-1])
                if b>a:ax.axvspan(a,b,color=state_colors[r["label"]],alpha=.09)
            ax.set_xlabel("Время эксперимента, с")
        state_colors={label:f"C{i%10}" for i,label in enumerate(dict.fromkeys(r["label"] for r in states))}
        if events:
            names=list(dict.fromkeys(r["label"] for r in events))
            fig,ax=plt.subplots(figsize=(13,max(3,len(names)*.34+1)))
            for i,r in enumerate(states):
                a=max(ts[0],boundaries[i]);b=min(ts[-1],boundaries[i+1] if i+1<len(states) else ts[-1])
                if b>a:ax.barh(names.index(r["label"]),b-a,left=a,color=state_colors[r["label"]],height=.45)
            for r in events:
                at=float(r["elapsed_s"])
                if ts[0]<=at<=ts[-1]:ax.plot(at,names.index(r["label"]),"|",color="black")
            ax.set_yticks(range(len(names)),labels=names);ax.set_xlim(ts[0],max(ts[-1],ts[0]+.01))
            ax.set_xlabel("Время эксперимента, с");save(fig,"events")
        fig,ax=plt.subplots(figsize=(13,4))
        y=axes.copy()
        y[1:][(di!=1)|(dt<=0)]=np.nan
        ax.plot(ts,y,lw=.45,rasterized=True);ax.set_ylabel("Ax, Ay, Az, g");ax.legend(["X","Y","Z"]);annotate(ax)
        save(fig,"acceleration")
        fig,axs=plt.subplots(4,1,figsize=(13,10),sharex=True)
        for ax,col,title in zip(axs,["dominant_frequency_total_hz","rms_total_g","dominant_amplitude_g"],
            ["Частота пика, Гц","Объединённый RMS, g","Амплитуда пика, g"]):
            ax.plot(times,[r.get(col,np.nan) for r in features],lw=1);ax.set_ylabel(title);annotate(ax)
        for lo,hi in bands:
            axs[3].plot(times,[r.get(f"bandpower_{lo:g}_{hi:g}_g2",np.nan) for r in features],label=f"{lo}–{hi} Гц")
        for rank in (2,3):
            axs[2].plot(times,[r.get(f"peak_{rank}_g",np.nan) for r in features],label=f"Пик {rank}")
        axs[2].legend()
        axs[3].legend();axs[3].set_ylabel("Мощность, g²");annotate(axs[3]);save(fig,"features")
        if ps:
            fig,ax=plt.subplots(figsize=(13,4))
            matrix=np.full((len(times),size//2+1),np.nan)
            matrix[[i for i,f in enumerate(features) if f]]=ps
            m=ax.pcolormesh(times,grid,matrix.T,shading="nearest",rasterized=True)
            fig.colorbar(m,ax=ax,label="Амплитуда, g");ax.set_ylabel("Частота, Гц");annotate(ax);save(fig,"spectrogram")
        fig,axs=plt.subplots(2,1,figsize=(13,6),sharex=True)
        pk=packets[key]
        axs[0].plot([float(r["receive_elapsed_s"]) for r in pk],[int(r["missing_packets"]) for r in pk],".")
        axs[0].set_ylabel("Пропуск номеров, пак.")
        axs[1].plot([float(r["receive_elapsed_s"]) for r in pk],[float(r["arrival_residual_s"]) for r in pk],".")
        axs[1].set_ylabel("Отклонение прихода, с")
        for ax in axs:annotate(ax)
        save(fig,"quality")
        group_stats={}
        for label in set(labels)-{""}:
            selected=[f for f,l in zip(features,labels) if l==label]
            stats={}
            for col in selected[0]:
                values=[f[col] for f in selected if f[col] is not None]
                if values:
                    stats[col]=dict(mean=float(np.mean(values)),std=float(np.std(values)),
                        quantiles_0_25_50_75_100=np.quantile(values,[0,.25,.5,.75,1]).tolist(),n=len(values))
            group_stats[label]=stats
        if group_stats:
            fig,ax=plt.subplots(figsize=(10,5))
            for label in group_stats:
                ax.hist([f["rms_total_g"] for f,l in zip(features,labels) if l==label],bins=24,alpha=.45,label=label)
            ax.set_xlabel("RMS, g");ax.set_ylabel("Число окон");ax.legend();save(fig,"states")
        save_json(folder/"statistics.json",dict(quality=quality,states=group_stats,bands_hz=bands,combine=combine,label_margin_s=label_margin))
        keys=sorted({k for f in features for k in f})
        with (folder/"features_recomputed.csv").open("w",newline="",encoding="utf-8") as out:
            w=csv.DictWriter(out,fieldnames=["window_center_s","valid","label"]+keys);w.writeheader()
            for t,f,l in zip(times,features,labels):w.writerow(dict(window_center_s=t,valid=int(bool(f)),label=l,**f))
        results.append((meta["experiment_id"]+" "+tag,times,[f.get("rms_total_g",np.nan) for f in features]))
    return results

def main():
    p=argparse.ArgumentParser()
    p.add_argument("folders",type=Path,nargs="+")
    p.add_argument("--size",type=int,default=512);p.add_argument("--hop",type=int,default=100)
    p.add_argument("--window",choices=["hann","rect"],default="hann")
    p.add_argument("--bands",default="0.5:3,3:10,10:30,30:45")
    p.add_argument("--combine",choices=["rss","strongest-axis"],default="rss")
    p.add_argument("--label-margin",type=float,default=0,help="exclude windows near manual state boundaries (seconds)")
    a=p.parse_args()
    bands=[tuple(map(float,b.split(":"))) for b in a.bands.split(",")]
    if any(len(b)!=2 or not 0<=b[0]<b[1]<=50 for b in bands):p.error("Invalid bands")
    all_runs=[]
    if a.label_margin<0:p.error("Negative label margin")
    for folder in a.folders:all_runs.extend(analyze_folder(folder,a.size,a.hop,a.window,bands,a.combine,a.label_margin))
    if len(a.folders)>1:
        fig,ax=plt.subplots(figsize=(13,5))
        for name,t,rms in all_runs:ax.plot(t,rms,label=name)
        ax.set_xlabel("Время эксперимента, с");ax.set_ylabel("RMS, g");ax.legend(fontsize=7)
        fig.tight_layout();fig.savefig(a.folders[0]/"plots"/"comparison.png",dpi=180);plt.close(fig)
if __name__=="__main__":main()
