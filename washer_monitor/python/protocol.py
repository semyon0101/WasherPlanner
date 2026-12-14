"""Washing Machine Lab wire format v2, little endian."""
from dataclasses import dataclass
from struct import Struct

HEADER = Struct("<2sBBBBHQQIQQIII")
SAMPLE = Struct("<Hhhh")
CAPACITY = 24
LSB_PER_G = (16384, 8192, 4096, 2048)

@dataclass(frozen=True)
class Frame:
    scale: int
    dlpf: int
    sensor: int
    boot: int
    seq: int
    index: int
    us: int
    missed: int
    errors: int
    dropped: int
    samples: tuple

    def encode(self):
        size = HEADER.size + SAMPLE.size * len(self.samples)
        data = HEADER.pack(b"WL", 2, len(self.samples), self.scale, self.dlpf, size,
                           self.sensor, self.boot, self.seq, self.index, self.us,
                           self.missed, self.errors, self.dropped)
        return data + b"".join(SAMPLE.pack(*sample) for sample in self.samples)

def decode(data):
    if len(data) < HEADER.size:
        raise ValueError("short header")
    magic, version, count, scale, dlpf, size, *values = HEADER.unpack_from(data)
    if magic != b"WL" or version != 2 or scale > 3 or dlpf != 3:
        raise ValueError("unsupported header")
    if not 1 <= count <= CAPACITY or len(data) != size or size != HEADER.size + SAMPLE.size * count:
        raise ValueError("bad length")
    samples = tuple(SAMPLE.iter_unpack(data[HEADER.size:]))
    if samples[0][0] or any(s[0] == 0 for s in samples[1:]):
        raise ValueError("bad sample interval")
    return Frame(scale, dlpf, *values, samples)
