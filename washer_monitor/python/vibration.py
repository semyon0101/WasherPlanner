"""Blind offline inference on a WL v2 raw stream. All frequencies use the Sensor clock."""
import argparse
import csv
import hashlib
import io
import json
import zipfile
from array import array
from contextlib import contextmanager
from pathlib import Path

import numpy as np


N, HOP = 512, 100
HANN = np.hanning(N + 1)[:-1]
BANDS = ((0.5, 3), (3, 10), (10, 30), (30, 45), (45, 50))


@contextmanager
def member(path, name):
    if path.is_dir():
        with (path / name).open(encoding="utf-8-sig", newline="") as stream:
            yield stream
    else:
        with zipfile.ZipFile(path) as archive:
            matches = [p for p in archive.namelist() if Path(p).name == name]
            if len(matches) != 1:
                raise ValueError(f"Expected exactly one {name}")
            with archive.open(matches[0]) as data, io.TextIOWrapper(data, encoding="utf-8-sig", newline="") as stream:
                yield stream


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def raw_digest(path):
    if path.is_dir():
        return digest(path/"raw_data.csv")
    with zipfile.ZipFile(path) as archive:
        names=[p for p in archive.namelist() if Path(p).name=="raw_data.csv"]
        if len(names)!=1:
            raise ValueError("Expected exactly one raw_data.csv")
        with archive.open(names[0]) as stream:
            return hashlib.file_digest(stream,"sha256").hexdigest()


def table(path, rows):
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, keys)
        writer.writeheader()
        writer.writerows(rows)


def load_raw(path):
    indices, micros, elapsed, axes, flagged = (array(t) for t in ("q", "q", "d", "d", "B"))
    stream_id = None
    with member(path, "raw_data.csv") as data:
        for r in csv.DictReader(data):
            key = tuple(r[k] for k in ("experiment_id", "sensor_id", "boot_id"))
            if stream_id and key != stream_id:
                raise ValueError("Multiple streams: analyze individual boots separately")
            stream_id = key
            if "late" in r["quality_flags"].split("|"):
                continue  # The recorder also excludes late arrivals from live windows.
            indices.append(int(r["sample_index"]))
            micros.append(int(r["device_timestamp_us"]))
            elapsed.append(float(r["elapsed_s"]))
            axes.extend(float(r[k]) for k in ("ax_g", "ay_g", "az_g"))
            flagged.append(bool(r["quality_flags"]))
    if len(indices) < N:
        raise ValueError("Insufficient samples for a complete window")
    if np.any(np.diff(indices)<0) or np.any(np.diff(elapsed)<0):
        raise ValueError("Unordered stream or clock reset")
    return tuple(np.asarray(x) for x in (indices, micros, elapsed)) + (
        np.asarray(axes).reshape(-1, 3), np.asarray(flagged))


def power(x):
    spec = np.fft.rfft((x - x.mean(axis=0)) * HANN[:, None], axis=0)
    p = abs(spec)**2 / (N * (HANN @ HANN))
    p[1:-1] *= 2
    return p


def family(p, df):
    peaks = np.flatnonzero((p[1:-1] > p[:-2]) & (p[1:-1] >= p[2:])) + 1
    lines = []
    for k in peaks:
        if k < 3 or k >= len(p)-2 or p[k] < max(12*np.median(p[1:]), .009*p.max(), 1e-16):
            continue
        left, mid, right = np.log(np.maximum(p[k-1:k+2], 1e-30))
        delta = .5*(left-right)/(left-2*mid+right)
        lines.append(((k+delta)*df, p[k-1:k+2].sum()))
    candidates = []
    for f, energy in lines:
        if f > 18 or f < .65:
            continue
        hits = {1: (f, energy)}
        for h in (2, 3):
            near = [line for line in lines if abs(line[0]-h*f) <= .85*df]
            if near:
                hits[h] = min(near, key=lambda line: abs(line[0]-h*f))
        if len(hits) >= 2:
            fraction = sum(v[1] for v in hits.values()) / p.sum()
            score = fraction * (1 + .15*(len(hits)-2))
            candidates.append((score, fraction, hits))
    candidates.sort(key=lambda c: c[0], reverse=True)
    if not candidates or candidates[0][1] < .45:
        return {}
    score, fraction, hits = candidates[0]
    if len(candidates) > 1 and candidates[1][0] > .82*score:
        return {}
    f0 = sum(h*f*w for h,(f,w) in hits.items()) / sum(h*h*w for h,(_,w) in hits.items())
    result = dict(candidate_hz=f0, family_fraction=fraction, orders=len(hits))
    for h,(f,w) in hits.items():
        result.update({f"h{h}_hz": f, f"h{h}_g2": w})
    return result


def features(x, rate):
    dyn = x-x.mean(axis=0)
    rms_axis = np.sqrt(np.mean(dyn**2, axis=0))
    rms = np.linalg.norm(rms_axis)
    peak = np.linalg.norm(dyn, axis=1).max()
    axes_power = power(x)
    p = axes_power.sum(axis=1)
    df = rate/N
    freq = np.arange(len(p))*df
    prob = p[p>0]/max(p.sum(), 1e-30)
    r = dict(rate_hz=rate, rms_g=rms, peak_g=peak, crest=peak/max(rms,1e-15),
             entropy=-np.sum(prob*np.log(prob))/np.log(len(p)), max_peak_hz=np.argmax(p[1:])*df+df)
    for a,v,w in zip("xyz", rms_axis, np.ptp(x, axis=0)):
        r.update({f"rms_{a}_g": v, f"p2p_{a}_g": w})
    for lo,hi in BANDS:
        r[f"band_{lo}_{hi}_g2"] = p[(freq>=lo)&(freq<hi)].sum()
    # Linear, biased autocorrelation, normalized by total zero-lag energy.
    ac = np.fft.irfft((abs(np.fft.rfft(dyn, n=2*N, axis=0))**2).sum(axis=1))
    lags = np.arange(max(2,round(rate/18)), int(rate/.65)+1)
    peaks = lags[(ac[lags]>ac[lags-1]) & (ac[lags]>=ac[lags+1])]
    if len(peaks) and ac[0]>0:
        lag = peaks[np.argmax(ac[peaks])]
        r.update(ac_hz=rate/lag, ac_strength=ac[lag]/ac[0])
    bins = np.arange(4, min(int(18/df), (len(p)-1)//3)+1)
    logp = np.log(np.maximum(p,1e-30))
    r["hps_hz"] = bins[np.argmax(logp[bins]+logp[2*bins]+logp[3*bins])]*df
    r.update(family(p, df))
    return r, p


class Tracker:
    def __init__(self):
        self.state = self.pending = "UNKNOWN"
        self.count = self.streak = 0
        self.previous = None

    def step(self, r):
        if not r["valid"]:
            self.__init__()
            return dict(state="UNKNOWN", confidence="invalid")
        rms = r["rms_g"]
        f = r.get("candidate_hz") if rms >= .003 else None
        if f is None:
            self.streak = 0
        elif self.previous is not None and abs(f-self.previous) <= max(.4,.06*f):
            self.streak += 1
        else:
            self.streak = 1
        self.previous = f
        tracked = self.streak >= 3
        spin = tracked and f >= (3.5 if self.state=="SPIN" else 4) and rms >= (.012 if self.state=="SPIN" else .020)
        if spin:
            target = "SPIN"
        elif rms >= .0045 or (rms > .003 and self.state in ("ACTIVE","SPIN")):
            target = "ACTIVE"
        elif rms <= .003 or self.state=="REST":
            target = "REST"
        else:
            target = "UNKNOWN"
        self.count = self.count+1 if self.pending==target else 1
        self.pending = target
        if self.count >= (3 if target=="SPIN" or self.state=="SPIN" else 2):
            self.state = target
        out = dict(state=self.state, confidence="unresolved")
        if tracked and self.state in ("ACTIVE","SPIN"):
            out.update(rpm=60*f, confidence="three_lines" if r["orders"]==3 else "two_lines")
        return out


class Cycle:
    """Causal evidence for booking. A quiet machine may still be locked or loaded."""
    def __init__(self):
        self.spin_since = self.rest_since = self.high_since = self.low_since = None
        self.phase = "UNCONFIRMED"

    def step(self, state, now, rms):
        if rms is not None and rms>=.020:
            if self.high_since is None:
                self.high_since=now
            if now-self.high_since>=5 and self.phase in ("UNCONFIRMED","AFTER_SPIN"):
                self.phase="SPIN_CANDIDATE"
        else:
            self.high_since=None
        if rms is not None and rms<.012:
            if self.low_since is None:
                self.low_since=now
            if now-self.low_since>=5:
                if self.phase=="SUSTAINED_SPIN":
                    self.phase="AFTER_SPIN"
                elif self.phase=="SPIN_CANDIDATE":
                    self.phase="UNCONFIRMED"
        else:
            self.low_since=None
        if state=="SPIN":
            if self.spin_since is None:
                self.spin_since=now
            if now-self.spin_since>=30:
                self.phase="SUSTAINED_SPIN"
        else:
            self.spin_since=None
        if state=="REST":
            if self.rest_since is None:
                self.rest_since=now
            if self.phase=="AFTER_SPIN" and now-self.rest_since>=60:
                self.phase="END_CANDIDATE"
        else:
            self.rest_since=None
            if self.phase=="END_CANDIDATE":
                self.phase="UNCONFIRMED"
        return self.phase


def predict(path, out):
    i,us,t,x,flags = load_raw(path)
    di,dt = np.diff(i),np.diff(us)
    clean = (di==1)&(dt>0)
    starts = np.arange(i[0],i[-1]-N+2,HOP)
    if not len(starts):
        raise ValueError("Insufficient index span")
    out.mkdir(parents=True, exist_ok=False)
    rows, spectra, tracker, cycle = [], [], Tracker(), Cycle()
    transitions=[]
    prev_state,prev_phase="UNKNOWN","UNCONFIRMED"
    for first in starts:
        a,b = np.searchsorted(i,[first,first+N])
        t0,t1 = np.interp([first,first+N-1], i,t)
        reason = ""
        if b-a!=N or np.any(di[a:b-1]!=1):
            reason = "indices"
        elif np.any(abs(dt[a:b-1]-10000)>2000):
            reason = "timing"
        elif flags[a:b].any() or not np.isfinite(x[a:b]).all():
            reason = "flag_or_nonfinite"
        decision=t[np.searchsorted(i,first+N-1)]
        row = dict(first_index=first,start_s=t0,end_s=t1,decision_s=decision,center_s=(t0+t1)/2,valid=int(not reason),reason=reason)
        p = np.full(N//2+1,np.nan)
        if not reason:
            feat,p = features(x[a:b],(N-1)*1e6/(us[b-1]-us[a]))
            row.update(feat)
        row.update(tracker.step(row))
        state=row["state"]
        phase=cycle.step(state,decision,row.get("rms_g"))
        row["phase"]=phase
        if (state,phase)!=(prev_state,prev_phase):
            causes=[]
            if state!=prev_state:
                causes.append({"REST":"RMS below rest gate", "ACTIVE":"motion gate or spin evidence lost",
                               "SPIN":"tracked harmonic family and elevated RMS", "UNKNOWN":reason or "ambiguous RMS"}[state])
            if phase!=prev_phase:
                causes.append({"SPIN_CANDIDATE":"5 s elevated vibration", "SUSTAINED_SPIN":"30 s confirmed spin", "AFTER_SPIN":"5 s low RMS after sustained spin",
                               "END_CANDIDATE":"60 s continuous rest after sustained spin",
                               "UNCONFIRMED":"candidate evidence interrupted"}[phase])
            confidence="provisional" if phase in ("END_CANDIDATE","SPIN_CANDIDATE") else {"UNKNOWN":"insufficient","ACTIVE":"motion_proxy",
                        "REST":"low_acceleration","SPIN":row["confidence"]}[state]
            transitions.append(dict(decision_s=float(decision),from_state=prev_state,to_state=state,
                                    from_phase=prev_phase,to_phase=phase,reason=" + ".join(causes),confidence=confidence,
                                    rms_g=row.get("rms_g"),rpm=row.get("rpm")))
        prev_state,prev_phase=state,phase
        rows.append(row)
        spectra.append(p)
    table(out/"windows.csv", rows)
    table(out/"transitions.csv",transitions)
    (out/"fsm.json").write_text(json.dumps(dict(schema_version=1,timebase="sensor mapped to elapsed seconds",
        availability="unverified",transitions=transitions),allow_nan=False),encoding="utf-8")
    segments=[]
    for row in rows:
        if not segments or row["state"]!=segments[-1]["state"]:
            if segments:
                segments[-1]["end_s"]=row["decision_s"]
            segments.append(dict(state=row["state"],start_s=row["decision_s"]))
    segments[-1]["end_s"]=t[-1]
    table(out/"segments.csv",segments)
    breaks=np.where((di!=1)|(abs(dt-10000)>2000))[0]
    table(out/"discontinuities.csv",[dict(left_index=i[j],right_index=i[j+1],left_s=t[j],right_s=t[j+1],
                                          delta_us=dt[j]) for j in breaks])
    audit=dict(implementation_sha256=digest(Path(__file__)),windows_sha256=digest(out/"windows.csv"),
               raw_sha256=raw_digest(path),transitions_sha256=digest(out/"transitions.csv"),fsm_sha256=digest(out/"fsm.json"),
               samples=len(i),first_index=int(i[0]),last_index=int(i[-1]),start_s=t[0],end_s=t[-1],
               flagged_rows=int(flags.sum()),missing_slots=int(np.maximum(di-1,0).sum()),duplicates=int((di==0).sum()),
               device_rate_hz=1e6/dt[clean].mean() if clean.any() else None,
               windows=len(rows),valid=sum(r["valid"] for r in rows),numpy=np.__version__)
    (out/"prediction.json").write_text(json.dumps(audit,indent=2),encoding="utf-8")
    from .vibration_summary import fastest_plateau
    retrospective=dict(fastest_supported_plateau=fastest_plateau(rows),availability="unverified",
                       end_candidates_s=[tr["decision_s"] for tr in transitions if tr["to_phase"]=="END_CANDIDATE"
                                         and tr["from_phase"]!="END_CANDIDATE"])
    (out/"retrospective.json").write_text(json.dumps(retrospective,indent=2),encoding="utf-8")
    from .vibration_plots import plot
    plot(out,t,x,breaks,rows,np.array(spectra))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("new_output",type=Path)
    args=parser.parse_args()
    predict(args.archive,args.new_output)
