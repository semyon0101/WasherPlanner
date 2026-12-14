"""Single-owner session writer. Times supplied by acquisition at ingress."""
import csv
import json
import math
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from .acquisition import Clock, Sequence
from .protocol import decode, LSB_PER_G
from .signal_processing import analyze, BANDS

def utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")

def save_json(path, data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    tmp.replace(path)

class Table:
    def __init__(self, path, columns):
        self.file=path.open("x",newline="",encoding="utf-8")
        self.writer=csv.DictWriter(self.file,fieldnames=columns)
        try:
            self.writer.writeheader()
        except Exception:
            self.file.close()
            raise

    def row(self, **values):
        self.writer.writerow(values)

class Session:
    def __init__(self, root, metadata, *, simulated=False, hardware_simulated=False, size=512, hop=100):
        if size<4 or size & (size-1) or not 1<=hop<=size:
            raise ValueError("Invalid analysis window/hop")
        self.size,self.hop=size,hop
        self.start=time.monotonic()
        if simulated and hardware_simulated:
            raise ValueError("Choose one measurement source")
        source="HARDWARE_SIMULATED" if hardware_simulated else ("SIMULATED" if simulated else "DEVICE")
        prefix="experiment" if source=="DEVICE" else source
        self.id=prefix+"_"+datetime.now().strftime("%Y%m%d_%H%M%S_")+uuid.uuid4().hex[:10]
        self.path=Path(root)/self.id
        self.path.mkdir(parents=True)
        (self.path/"plots").mkdir()
        self.meta=dict(metadata,experiment_id=self.id,source=source,
                       start_utc=utc(),protocol_version=2,software_version="0.2",sample_rate_nominal_hz=100,
                       window_size=size,hop_size=hop,window="hann",bands_hz=BANDS,dlpf_cfg=3,smplrt_div=9,
                       clock_model="first packet arrival minus last device timestamp per boot",
                       absolute_sync_uncertainty_s=None)
        save_json(self.path/"metadata.json",self.meta)
        self.tables={}
        def table(name,cols):
            try:
                self.tables[name]=Table(self.path/(name+".csv"),cols.split())
            except Exception:
                for opened in self.tables.values():
                    opened.file.close()
                raise
        table("raw_data","experiment_id sensor_id boot_id packet_id sample_index device_timestamp_us elapsed_s receive_timestamp_utc ax_raw ay_raw az_raw ax_g ay_g az_g quality_flags")
        table("packets","sensor_id boot_id packet_id first_index count device_us received_utc receive_elapsed_s status missing_packets recovered_packet pending_packets missed_slots i2c_errors queue_drops range_g arrival_residual_s")
        table("events","event_id experiment_id event_timestamp_utc elapsed_s event_type label confidence source comment replaces_event_id")
        table("diagnostics","elapsed_s code detail")
        features,_,_=analyze([(0,0,0)]*size,100)
        table("features","sensor_id boot_id first_index window_start_s window_end_s window_center_s window_size sample_rate_hz valid_samples missing_samples valid_window jitter_max_us "+" ".join(features))
        self.streams={}
        self.counts=dict(packets=0,samples=0,duplicates=0,late=0,missing_packets=0,invalid_packets=0,saturated=0,windows=0,invalid_windows=0)
        self.last_flush=time.monotonic()
        self.latest=None
        self.counts.update(detected_missing_packets=0,recovered_packets=0)
        self.live=deque(maxlen=3000)
        self.closed=False
        self.ranges={}
        self.device_counters={}
        self.next_end={}
        self.counts.update(i2c_errors=0,missed_device_slots=0,sensor_queue_drops=0)

    def elapsed(self):
        return time.monotonic()-self.start

    def diagnostic(self, code, detail, elapsed=None):
        self.tables["diagnostics"].row(elapsed_s=self.elapsed() if elapsed is None else elapsed,code=code,detail=detail)

    def event(self,label,event_type="instant",confidence="high",comment="",elapsed=None,replaces="",observed_utc=None,source="observer"):
        event_id=uuid.uuid4().hex
        self.tables["events"].row(event_id=event_id,experiment_id=self.id,event_timestamp_utc=observed_utc or utc(),
            elapsed_s=self.elapsed() if elapsed is None else elapsed,event_type=event_type,label=label,
            confidence=confidence,source=source,comment=comment,replaces_event_id=replaces)
        self.tables["events"].file.flush()
        return event_id

    def ingest(self,data,host_s,received):
        try:
            f=decode(data)
        except ValueError as error:
            self.counts["invalid_packets"]+=1
            self.diagnostic("invalid_packet",str(error),host_s)
            return
        key=f.sensor,f.boot
        self.ranges.setdefault(key,set()).add(2<<f.scale)
        last_us=f.us+sum(s[0] for s in f.samples)
        if key not in self.streams:
            self.streams[key]=(Sequence(),Clock(host_s,last_us),deque(maxlen=self.size),f.index)
            self.next_end[key]=f.index+self.size-1
            self.diagnostic("stream_start",str(key),host_s)
        seq,clock,window,origin=self.streams[key]
        previous_recovered=seq.recovered
        status,missing=seq.observe(f.seq)
        recovered=seq.recovered-previous_recovered
        residual=clock.observe(host_s,last_us)
        self.counts["packets"]+=1
        self.counts["detected_missing_packets"]+=missing
        self.counts["recovered_packets"]+=recovered
        self.counts["missing_packets"]+=missing-recovered
        if status not in ("late","duplicate"):
            counters=(f.errors,f.missed,f.dropped)
            previous=self.device_counters.get(key,counters)
            for name,new,old in zip(("i2c_errors","missed_device_slots","sensor_queue_drops"),counters,previous):
                self.counts[name]+=(new-old)&0xffffffff
            self.device_counters[key]=counters
        self.tables["packets"].row(sensor_id=f.sensor,boot_id=f.boot,packet_id=f.seq,first_index=f.index,
            count=len(f.samples),device_us=f.us,received_utc=received,receive_elapsed_s=host_s,status=status,
            missing_packets=missing,recovered_packet=recovered,pending_packets=seq.pending,
            missed_slots=f.missed,i2c_errors=f.errors,queue_drops=f.dropped,
            range_g=2<<f.scale,arrival_residual_s=residual)
        if status=="duplicate":
            self.counts["duplicates"]+=1
            return
        if status=="late":
            self.counts["late"]+=1
        last_index=window[-1][0] if window else None
        if last_index is not None and f.index!=last_index+1 and status!="late":
            self.diagnostic("sample_gap",f"{key} expected {last_index+1} received {f.index}",host_s)
        us=f.us
        for i,(dt,x,y,z) in enumerate(f.samples):
            us+=dt
            index=f.index+i
            axes=tuple(v/LSB_PER_G[f.scale] for v in (x,y,z))
            elapsed=clock.elapsed(us)
            clip="".join(a for a,v in zip("xyz",(x,y,z)) if v in (-32768,32767))
            flags=[flag for flag in ("clip_"+clip if clip else "", "late" if status=="late" else "") if flag]
            self.counts["samples"]+=1
            self.counts["saturated"]+=bool(clip)
            self.tables["raw_data"].row(experiment_id=self.id,sensor_id=f.sensor,boot_id=f.boot,packet_id=f.seq,
                sample_index=index,device_timestamp_us=us,elapsed_s=elapsed,receive_timestamp_utc=received,
                ax_raw=x,ay_raw=y,az_raw=z,ax_g=axes[0],ay_g=axes[1],az_g=axes[2],quality_flags="|".join(flags))
            if status=="late":
                continue
            while self.next_end[key]<index:
                boundary=self.next_end[key]
                self.analyze_window(key,window,boundary,elapsed+(boundary-index)*.01)
                self.next_end[key]+=self.hop
            self.live.append((key,elapsed,axes,index))
            window.append((index,us,elapsed,axes,bool(clip)))
            if index==self.next_end[key]:
                self.analyze_window(key,window,index,elapsed)
                self.next_end[key]+=self.hop
        if time.monotonic()-self.last_flush>=1:
            self.flush()

    def analyze_window(self,key,buffer,end,estimated_end_s):
        first=end-self.size+1
        rows=[r for r in buffer if first<=r[0]<=end]
        span=rows[-1][1]-rows[0][1] if rows else 0
        rate=(rows[-1][0]-rows[0][0])*1e6/span if span>0 else 0
        jitter=max((abs(b[1]-a[1]-10000) for a,b in zip(rows,rows[1:])),default=0)
        valid=(len(rows)==self.size and jitter<=2000 and not any(r[4] for r in rows)
               and all(b[0]==a[0]+1 for a,b in zip(rows,rows[1:])))
        features,bins,spectra=analyze([r[3] for r in rows],rate) if valid else ({},[],[])
        start_s=rows[0][2] if rows and rows[0][0]==first else estimated_end_s-(self.size-1)*.01
        end_s=estimated_end_s
        record=dict(sensor_id=key[0],boot_id=key[1],first_index=first,window_start_s=start_s,
            window_end_s=end_s,window_center_s=(start_s+end_s)/2,window_size=self.size,sample_rate_hz=rate,
            valid_samples=len(rows),missing_samples=self.size-len(rows),valid_window=int(valid),jitter_max_us=jitter,**features)
        self.tables["features"].row(**record)
        self.latest=(record,bins,spectra)
        self.counts["windows"]+=1
        self.counts["invalid_windows"]+=not valid

    def flush(self):
        for table in self.tables.values():
            table.file.flush()
        self.last_flush=time.monotonic()

    def close(self, error_message=""):
        if self.closed:
            return
        error=None
        for table in self.tables.values():
            try:
                table.file.close()
            except OSError as exc:
                error=error or exc
        self.closed=True
        if error:raise error
        self.meta["streams"]=[dict(sensor_id=k[0],boot_id=k[1],offset_s=c.offset,
            range_g=sorted(self.ranges[k]),pending_packets=seq.pending,recovered_packets=seq.recovered,
            residual_min_s=c.min_residual,residual_max_s=c.max_residual) for k,(seq,c,_,_) in self.streams.items()]
        save_json(self.path/"metadata.json",self.meta)
        save_json(self.path/"report.json",dict(end_utc=utc(),status="failed" if error_message else "complete",
            error=error_message or None,**self.counts))
