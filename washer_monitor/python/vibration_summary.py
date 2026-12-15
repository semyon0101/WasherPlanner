"""Retrospective run summary. Never imported by the streaming state machines."""
import numpy as np


def fastest_plateau(rows):
    """Highest median over 32 consecutive qualified windows, robust spread <= 8%."""
    best=None
    block=[]
    for r in rows:
        if r["state"]!="SPIN" or not r.get("rpm"):
            block.clear()
            continue
        block.append(r)
        if len(block)>32:
            block.pop(0)
        if len(block)==32:
            lo,mid,hi=np.quantile([v["rpm"] for v in block],[.1,.5,.9])
            if hi-lo<=.08*mid and (best is None or mid>best["rpm"]):
                best=dict(rpm=mid,p10_rpm=lo,p90_rpm=hi,start_s=block[0]["start_s"],end_s=r["end_s"])
    return best
