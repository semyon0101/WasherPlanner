"""Deterministic local v2 source. No broker required."""
import argparse
import math
import random
from datetime import datetime,timezone,timedelta
from .protocol import Frame
from .recorder import Session

STAGES=("Фон","Синус 1 Гц","Синус 2 Гц","Синус 3 Гц","Синус 15 Гц","Синус 20 Гц",
        "Синус 25 Гц","Пауза","Изменение частоты","Две гармоники")

def generate(seconds,seed=1,faults=True):
    rng=random.Random(seed)
    held=None
    index=seq=missed=0
    boot=1
    count=int(seconds*100)
    pos=0
    while pos<count:
        if faults and pos>=count//2 and boot==1:
            boot=2
            index=seq=missed=0
        if faults and seq%53==21:
            index+=1; missed+=1;pos+=1
        n=min(24,count-pos)
        if n<=0:break
        samples=[]
        for j in range(n):
            t=(pos+j)/100
            stage=int(t//6)%10
            freq=(0,1,2,3,15,20,25,0,0,15)[stage]
            phase=2*(t%6)+0.5*(t%6)**2 if stage==8 else freq*t
            wave=(0.03+0.02*math.sin(t))*math.sin(2*math.pi*phase)
            if stage==9:
                wave+=0.02*math.sin(2*math.pi*3*t)
            x=int((wave+rng.gauss(0,.001))*16384)
            samples.append((10000 if j else 0,32767 if faults and seq==22 and j==1 else x,x//2,16384-x//4))
        f=Frame(0,3,1,boot,seq,index,index*10000,missed,0,0,tuple(samples))
        arrival=(pos+n)/100+.015+rng.random()*.003
        if faults and seq%37==11:
            held=f.encode()
        elif not faults or seq%41!=9:
            yield arrival,f.encode()
            if held:
                yield arrival+.0001,held
                held=None
            if faults and seq%31==8:
                yield arrival+.0002,f.encode()
        index+=n;seq+=1;pos+=n

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--seconds",type=float,default=120)
    p.add_argument("--seed",type=int,default=1)
    p.add_argument("--clean",action="store_true")
    args=p.parse_args()
    s=Session("simulated_experiments",{"seed":args.seed,"simulated_duration_s":args.seconds},simulated=True)
    start=datetime.now(timezone.utc)
    try:
        for i in range(math.ceil(args.seconds/6)):
            at=6*i
            s.event(STAGES[i%len(STAGES)],"state",elapsed=at,observed_utc=(start+timedelta(seconds=at)).isoformat(),source="simulator")
        for elapsed,data in generate(args.seconds,args.seed,not args.clean):
            s.ingest(data,elapsed,(start+timedelta(seconds=elapsed)).isoformat())
    finally:
        s.close()
    print(s.path)

if __name__=="__main__":
    main()
