"""Retrospective scoring only. Does not call the predictor or edit its output."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import numpy as np

from .vibration import digest, member, raw_digest, table
from .vibration_html import report

LABELS={"Остановка барабана":"stop","Возобновление вращения":"resume","Начало отжима":"spin","Конец программы":"end"}
TOL=5.


def aligned(manual,automatic):
    """Monotonic one-to-one assignment, maximize hits then minimize total |delay|."""
    m,n=len(manual),len(automatic)
    dp=[[(0,0.)]*(n+1) for _ in range(m+1)]
    action=np.zeros((m+1,n+1),dtype=int)
    for i in range(1,m+1):
        for j in range(1,n+1):
            options=[(dp[i-1][j],1),(dp[i][j-1],2)]
            err=abs(manual[i-1]-automatic[j-1])
            if err<=TOL:
                count,cost=dp[i-1][j-1]
                options.append(((count+1,cost-err),3))
            dp[i][j],action[i,j]=max(options)
    hits={}
    i,j=m,n
    while i*j:
        step=action[i,j]
        if step==3:
            hits[manual[i-1]]=automatic[j-1]
        if step!=2:
            i-=1
        if step!=1:
            j-=1
    return hits


def evaluate(path,pred,out,development_split=False):
    def saved(name):
        with (pred/name).open(encoding="utf-8") as f:
            return list(csv.DictReader(f))
    audit=json.loads((pred/"prediction.json").read_text())
    if (digest(pred/"windows.csv")!=audit["windows_sha256"] or raw_digest(path)!=audit["raw_sha256"]
        or digest(pred/"transitions.csv")!=audit["transitions_sha256"] or digest(pred/"fsm.json")!=audit["fsm_sha256"]):
        raise ValueError("Prediction checksum mismatch")
    rows=saved("windows.csv")
    with member(path,"features.csv") as f:
        original={int(r["first_index"]):int(r["valid_window"]) for r in csv.DictReader(f)}
    recomputed={int(r["first_index"]):int(r["valid"]) for r in rows}
    if original.keys()!=recomputed.keys():
        raise ValueError("Prediction and reference window indices differ")
    with member(path,"events.csv") as f:
        events=list(csv.DictReader(f))
    current,roots={},{}
    for e in events:
        root=roots.get(e["replaces_event_id"],e["event_id"])
        roots[e["event_id"]]=root
        current[root]=e
    manual=sorted((float(e["elapsed_s"]),e["comment"].strip() if e["label"]=="Другое событие" and
                   e["comment"].strip()=="Конец отжима" else e["label"]) for e in current.values() if e["confidence"]!="low")
    visible=sorted((float(e["elapsed_s"]),e["label"],e["comment"],e["confidence"]) for e in current.values())
    distinct=[]
    for t,label in manual:
        if not distinct or label!=distinct[-1][1] or t-distinct[-1][0]>1:
            distinct.append((t,label))
    trans=saved("transitions.csv")
    labels=dict(LABELS)
    if any(label=="Конец отжима" for _,label in distinct):
        labels["Конец отжима"]="spin_end"
    auto={k:[] for k in (*labels.values(),"spin_candidate","sustained_spin")}
    for tr in trans:
        t=float(tr["decision_s"])
        a,b=tr["from_state"],tr["to_state"]
        if a=="REST" and b=="ACTIVE":
            auto["resume"].append(t)
        if a in ("ACTIVE","SPIN") and b=="REST":
            auto["stop"].append(t)
        if b=="SPIN" and a!="SPIN":
            auto["spin"].append(t)
        if tr["from_phase"]!=tr["to_phase"]:
            for phase,kind in (("SPIN_CANDIDATE","spin_candidate"),("SUSTAINED_SPIN","sustained_spin")):
                if tr["to_phase"]==phase:
                    auto[kind].append(t)
            if tr["to_phase"]=="AFTER_SPIN" and "spin_end" in auto:
                auto["spin_end"].append(t)
        if tr["to_phase"]=="END_CANDIDATE" and tr["from_phase"]!="END_CANDIDATE":
            auto["end"].append(t)
    out.mkdir(parents=True,exist_ok=False)
    comparisons,metrics,full_hits=[],[],{}
    spans=[("full",0,audit["end_s"])]
    if development_split:
        spans.extend([("development",0,900),("internal",900,2900),("internal_observed",900,1021.688)])
    for cohort,lo,hi in spans:
        eligible=[r for r in rows if float(r["start_s"])>=lo and float(r["decision_s"])<=hi]
        if not eligible:
            continue
        # Purge window support and five causal warm-up hops at the boundary.
        lower=float(eligible[0]["decision_s"])+5 if lo else lo
        for label,kind in [*labels.items(),("Начало отжима","spin_candidate"),("Начало отжима","sustained_spin")]:
            ref=[t for t,l in distinct if l==label and lower<=t<=hi]
            got=[t for t in auto[kind] if lower<=t<=hi]
            hit=aligned(ref,got)
            if cohort=="full":
                full_hits[kind]=hit
            delays=[v-k for k,v in hit.items()]
            metrics.append(dict(cohort=cohort,event=kind,manual=len(ref),predicted=len(got),tp=len(hit),
                unmatched_predictions=len(got)-len(hit),fn=len(ref)-len(hit),
                median_delay_s=np.median(delays) if delays else None,
                median_abs_delay_s=np.median(np.abs(delays)) if delays else None))
            for t in ref:
                comparisons.append(dict(cohort=cohort,event=kind,manual_s=t,decision_s=hit.get(t),
                    delay_s=hit[t]-t if t in hit else None,result="hit" if t in hit else "miss"))
            for t in sorted(set(got)-set(hit.values())):
                comparisons.append(dict(cohort=cohort,event=kind,manual_s=None,decision_s=t,result="unmatched"))
    table(out/"metrics.csv",metrics)
    table(out/"event_matches.csv",comparisons)
    features_by_state={}
    durations=[]
    segments={(float(r["start_s"]),float(r["end_s"])):r["state"] for r in saved("segments.csv")}
    for (a,l),(b,next_label) in zip(distinct,distinct[1:]):
        kind=LABELS.get(l)
        if {kind,LABELS.get(next_label)}!={"stop","resume"} or b-a>40:
            continue
        group="manual_rest" if kind=="stop" else "manual_rotation"
        features_by_state.setdefault(group,[]).extend(r for r in rows if r["valid"]=="1" and float(r["start_s"])>=a and float(r["end_s"])<b)
        ca=full_hits[kind].get(a)
        cb=full_hits[LABELS[next_label]].get(b)
        length=cb-ca if (ca,cb) in segments else None
        durations.append(dict(group=group,start_s=a,end_s=b,manual_s=b-a,paired_auto_s=length))
    table(out/"durations.csv",durations)
    features_by_state["auto_spin"]=[r for r in rows if r["state"]=="SPIN" and r["valid"]=="1"]
    stats=[]
    for group,subset in features_by_state.items():
        for k in rows[0]:
            if not k.startswith(("rms","band","p2p","crest","peak_g","h1_","h2_","h3_","ac_","entropy","rpm")):
                continue
            v=[float(r[k]) for r in subset if r[k]]
            if v:
                stats.append(dict(group=group,feature=k,n=len(v),p10=np.quantile(v,.1),median=np.median(v),p90=np.quantile(v,.9)))
    table(out/"features_by_mode.csv",stats)
    summary=dict(raw_marks=len(events),effective=len(manual),distinct=len(distinct),label_counts=Counter(l for _,l in manual),
                 validity_disagreements=sum(v!=original[k] for k,v in recomputed.items()),match_tolerance_s=TOL,
                 prediction_sha256=audit["windows_sha256"])
    (out/"evaluation.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    report(pred,rows,visible,out/"comparison.html")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("archive","prediction","new_output"):
        p.add_argument(name,type=Path)
    p.add_argument("--development-split",action="store_true",help="Include the original Beko recording's time blocks")
    args=p.parse_args()
    evaluate(args.archive,args.prediction,args.new_output,args.development_split)
