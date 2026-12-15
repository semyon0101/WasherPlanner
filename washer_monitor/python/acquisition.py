"""Packet coverage per independent sensor boot and host clock observations."""
from bisect import bisect_right

class Sequence:
    def __init__(self):
        self.last = None
        self.first = None
        self.intervals = []  # sorted inclusive ranges of unwrapped received numbers
        self.recovered = 0
        self.pending = 0

    def observe(self, number):
        if self.last is None:
            self.first=self.last=number
            self.intervals.append((number,number))
            return "first",0
        delta=((number-self.last+0x80000000)&0xffffffff)-0x80000000
        absolute=self.last+delta
        pos=bisect_right(self.intervals,(absolute,float("inf")))
        if pos and absolute<=self.intervals[pos-1][1]:
            return "duplicate",0
        start=end=absolute
        if pos<len(self.intervals) and self.intervals[pos][0]==absolute+1:
            _,end=self.intervals.pop(pos)
        if pos and self.intervals[pos-1][1]==absolute-1:
            self.intervals[pos-1]=(self.intervals[pos-1][0],end)
        else:
            self.intervals.insert(pos,(start,end))
        if delta<0:
            if absolute>=self.first:
                self.pending-=1
                self.recovered+=1
            return "late",0
        self.last=absolute
        self.pending+=delta-1
        return ("gap" if delta>1 else "ok"),delta-1

class Clock:
    """First-packet upper-bound offset. Lower-envelope residuals expose buffering/drift."""
    def __init__(self, host_s, device_last_us):
        self.offset=host_s-device_last_us/1e6
        self.min_residual=0.0
        self.max_residual=0.0

    def elapsed(self, device_us):
        return self.offset+device_us/1e6

    def observe(self, host_s, last_us):
        residual=host_s-self.elapsed(last_us)
        self.min_residual=min(self.min_residual,residual)
        self.max_residual=max(self.max_residual,residual)
        return residual
