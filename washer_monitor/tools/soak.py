"""Accelerated end-to-end CSV integrity check, without RF, MQTT or GUI."""
import argparse
import csv
import hashlib
import json
import os
import struct
import sys
import time
from datetime import datetime,timezone,timedelta
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from python.recorder import Session
from python.protocol import decode
from python.simulator import generate

def peak_working_set():
    """Peak resident bytes of this Python process (not the venv launcher)."""
    if sys.platform!="win32":
        return None
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[("cb",wintypes.DWORD),("faults",wintypes.DWORD)]+[
            (name,ctypes.c_size_t) for name in ("peak","rss","qp","q","np","n","pf","pfp")]
    counters=Counters()
    counters.cb=ctypes.sizeof(counters)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(counters),counters.cb):
        raise ctypes.WinError()
    return counters.peak

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--hours",type=float,default=3)
    parser.add_argument("--gui",action="store_true",help="exercise Qt, writer queue, event and snapshot path")
    args=parser.parse_args()
    if args.hours<=0:parser.error("positive duration required")
    elapsed_start=time.monotonic()
    s=Session("simulated_experiments",{"validation":"accelerated", "hours":args.hours,"seed":29},simulated=True)
    print(s.path,flush=True)
    expected=hashlib.sha256()
    seen=set()
    row=struct.Struct("<QQIQQhhh")
    start=datetime.now(timezone.utc)
    lab=None
    if args.gui:
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from python.experiment_gui import Lab,Writer,W
        app=W.QApplication([])
        lab=Lab(True)
        lab.path=s.path
        lab.connected=True
        writer=Writer(s)
        lab.writer=writer
        writer.start()
        lab.show()
    high_water=refreshes=0
    last_gui=elapsed_start
    try:
        count=0
        peak_intervals=0
        for t,payload in generate(args.hours*3600,seed=29):
            f=decode(payload)
            received=(start+timedelta(seconds=t)).isoformat()
            if lab is None:
                s.ingest(payload,t,received)
            else:
                # Preserve simulated host times, pace the producer at queue capacity.
                while writer.inbox.qsize()>2048:
                    if writer.errors:raise RuntimeError(writer.errors)
                    app.processEvents()
                    time.sleep(.002)
                writer.inbox.put(("packet",payload,t,received))
                high_water=max(high_water,writer.inbox.qsize())
                if time.monotonic()-last_gui>=.75:
                    last_gui=time.monotonic()
                    lab.freeze.setChecked(refreshes%2==0)
                    lab.span.setValue(5+refreshes%20)
                    app.processEvents()
                    refreshes+=1
            # Independent oracle, also covers a held packet between a frame and its duplicate.
            identity=(f.sensor,f.boot,f.seq)
            if identity in seen:continue
            seen.add(identity)
            timestamp=f.us
            for i,(dt,x,y,z) in enumerate(f.samples):
                timestamp+=dt
                expected.update(row.pack(f.sensor,f.boot,f.seq,f.index+i,timestamp,x,y,z))
                count+=1
            if lab is None:peak_intervals=max(peak_intervals,len(s.streams[f.sensor,f.boot][0].intervals))
    finally:
        if lab is None:s.close()
        else:
            writer.stop();writer.join();lab.writer=None;lab.close()
            if writer.errors:raise RuntimeError(writer.errors)
    actual=hashlib.sha256()
    n=0
    with (s.path/"raw_data.csv").open(newline="",encoding="utf-8") as handle:
        for item in csv.DictReader(handle):
            actual.update(row.pack(*(int(item[k]) for k in ("sensor_id","boot_id","packet_id","sample_index","device_timestamp_us","ax_raw","ay_raw","az_raw"))))
            n+=1
    assert n==count==s.counts["samples"] and actual.digest()==expected.digest(), "raw CSV mismatch"
    print(json.dumps(dict(folder=str(s.path),simulated_hours=args.hours,wall_seconds=time.monotonic()-elapsed_start,
        rows=n,raw_sha256=actual.hexdigest(),peak_sequence_ranges_per_boot=peak_intervals if lab is None else None,
        gui=args.gui,gui_interactions=refreshes,queue_high_water=high_water,
        peak_working_set_bytes=peak_working_set(),
        csv_bytes=sum(p.stat().st_size for p in s.path.glob("*.csv")),**s.counts),indent=2))

if __name__=="__main__":main()
