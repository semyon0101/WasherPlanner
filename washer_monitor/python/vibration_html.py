"""Self-contained offline canvas report with shared zoom, cursor and event time."""
import base64
import csv
import json
from pathlib import Path


def report(out,rows,manual=None,destination=None):
    def number(row,k):
        return round(float(row[k]),5) if row.get(k) is not None and row.get(k)!="" else None
    data=[[number(r,"decision_s"),number(r,"rms_g"),number(r,"rpm"),r["state"],r["phase"],number(r,"center_s")] for r in rows]
    with (out/"transitions.csv").open(encoding="utf-8") as src:
        transitions=list(csv.DictReader(src))
    payload=json.dumps([data,transitions,manual or []],ensure_ascii=False).replace("<","\\u003c")
    template=Path(__file__).with_name("vibration_report.html").read_text(encoding="utf-8")
    heat=base64.b64encode((out/"spectrum.png").read_bytes()).decode()
    (destination or out/"report.html").write_text(template.replace("/*DATA*/",payload).replace("@HEAT@",heat),encoding="utf-8")
