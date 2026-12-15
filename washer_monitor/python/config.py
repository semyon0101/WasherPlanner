import json
from pathlib import Path

def settings(path=".env"):
    values={}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            k,v=line.split("=",1)
            values[k.strip()]=json.loads(v) if v.startswith('"') else v.strip()
    return values
