import csv
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from python.acquisition import Sequence
from python.recorder import Session
from python.simulator import generate
from python.protocol import decode
from test_protocol import WireTest as _Golden
GOLDEN=_Golden.fixture
del _Golden

def read(path):
    with path.open(encoding="utf-8",newline="") as handle:
        return list(csv.DictReader(handle))

class SessionTest(unittest.TestCase):
    def test_late_recovery_and_duplicates_midstream_across_wrap(self):
        from dataclasses import replace
        base=decode(GOLDEN)
        with TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True,size=4,hop=1)
            for boot in (11,12):
                for pos in (0,2,1,1,3,5):
                    packet=replace(base,boot=boot,seq=(0xfffffffe+pos)&0xffffffff,
                                   index=100+pos,us=10000*pos)
                    s.ingest(packet.encode(),pos+1,"test")
            s.close()
            report=json.loads((s.path/"report.json").read_text())
            self.assertEqual(report["missing_packets"],2)
            self.assertEqual(report["detected_missing_packets"],4)
            self.assertEqual(report["recovered_packets"],2)
            self.assertEqual(report["duplicates"],2)
            self.assertEqual(len(read(s.path/"raw_data.csv")),10)
            self.assertFalse(any(r["valid_window"]=="1" for r in read(s.path/"features.csv")))

    def test_old_duplicate_outside_recent_buffer(self):
        seq=Sequence()
        for n in range(2100):seq.observe(n)
        self.assertEqual(seq.observe(0),("duplicate",0))

    def test_sequence_wrap_and_late(self):
        seq=Sequence()
        self.assertEqual([seq.observe(x) for x in (0xfffffffe,0,0,0xffffffff,1)],
            [("first",0),("gap",1),("duplicate",0),("late",0),("ok",0)])

    def test_cpp_fixture(self):
        tool=Path.home()/".platformio/packages/toolchain-xtensa-esp32/bin"
        compiler=tool/"xtensa-esp32-elf-g++.exe"
        if not compiler.exists():self.skipTest("Xtensa toolchain unavailable")
        with TemporaryDirectory() as tmp:
            obj=Path(tmp)/"gold.o"
            binary=Path(tmp)/"gold.bin"
            subprocess.run([compiler,"-std=c++11","-c","tests/golden.cpp","-o",obj],check=True)
            subprocess.run([tool/"xtensa-esp32-elf-objcopy.exe","-O","binary","-j",".fixture",obj,binary],check=True)
            self.assertEqual(binary.read_bytes()[:64],GOLDEN)

    def test_record_and_close(self):
        with TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True)
            source=list(generate(7,123,False))
            for t,p in source:s.ingest(p,t,"2026-01-01T00:00:00+00:00")
            t,p=source[-1]
            s.ingest(p,t,"2026-01-01T00:00:00+00:00")
            old=s.event("Фон","state",elapsed=.125)
            s.event("Фон","state",elapsed=.25,replaces=old)
            s.close()
            raw=read(s.path/"raw_data.csv")
            self.assertEqual(len(raw),700)
            self.assertAlmostEqual(float(raw[-1]["elapsed_s"])-float(raw[0]["elapsed_s"]),6.99)
            self.assertEqual(float(raw[0]["ax_g"]),int(raw[0]["ax_raw"])/16384)
            features=read(s.path/"features.csv")
            self.assertEqual([r["first_index"] for r in features],["0","100"])
            self.assertTrue(all(r["valid_window"]=="1" for r in features))
            events=read(s.path/"events.csv")
            self.assertEqual(events[1]["replaces_event_id"],events[0]["event_id"])
            self.assertEqual(float(events[1]["elapsed_s"]),.25)
            self.assertEqual(json.loads((s.path/"report.json").read_text())["duplicates"],1)

    def test_faults_preserve_gaps_and_boot(self):
        with TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True)
            for t,p in generate(30,seed=19):s.ingest(p,t,"2026-01-01T00:00:00+00:00")
            s.close()
            self.assertEqual(len(s.streams),2)
            self.assertGreater(s.counts["invalid_windows"],0)
            self.assertGreater(s.counts["late"],0)
            self.assertEqual(s.counts["saturated"],2)
            self.assertGreater(s.counts["missing_packets"],0)
