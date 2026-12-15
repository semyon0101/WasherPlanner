import csv
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from python.protocol import Frame
from python.signal_processing import analyze
from python.recorder import Session
from python.offline_analysis import analyze_folder, effective_events, records
from python.simulator import generate

class QualityTest(unittest.TestCase):
    def test_nyquist_rect_hann_and_dc(self):
        for window in ("rect","hann"):
            result,_,_=analyze([(3+.25*(-1)**n,1,0) for n in range(512)],100,window)
            self.assertAlmostEqual(result["dominant_amplitude_g"],.25)
            self.assertEqual(result["dominant_frequency_total_hz"],50)
            self.assertEqual(result["peak_1_hz"],50)
            self.assertAlmostEqual(result["rms_total_g"],.25)
            self.assertIsNone(result["dominant_frequency_y_hz"])

    def test_quadrature_power_and_resolved_harmonics(self):
        axes=[(.2*math.cos(2*math.pi*n/32),.2*math.sin(2*math.pi*n/32),.1*math.cos(2*math.pi*n/8)) for n in range(512)]
        f,_,_=analyze(axes,100,bands=((0,50),))
        self.assertAlmostEqual(f["bandpower_0_50_g2"],.045)
        self.assertAlmostEqual(f["rms_total_g"],math.sqrt(.045))
        self.assertAlmostEqual(f["dominant_amplitude_g"],math.sqrt(.08))
        self.assertEqual(f["peak_2_hz"],12.5)
        f,_,_=analyze(axes,100,combine="strongest-axis")
        self.assertAlmostEqual(f["dominant_amplitude_g"],.2)

    def test_recovery_drift_states_and_crash_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True,size=32,hop=16)
            for i in range(320):
                axes=tuple((0 if k==0 else 10000,100 if k%2 else -100,0,16384) for k in range(24))
                f=Frame(0,3,5,3,i,i*24,240000*i,0,0,0,axes)
                last=(i*24+23)*.01
                host=last*1.0001+.03+max(0,5-i*.23)
                s.ingest(f.encode(),host,"synthetic")
            old=s.event("ошибка","state",elapsed=20)
            s.event("фон","state",elapsed=0,replaces=old)
            s.event("переход","uncertain",elapsed=30)
            s.event("вращение","state",elapsed=50)
            s.close("injected failure")
            self.assertEqual([r["label"] for r in effective_events(s.path/"events.csv")],["фон","переход","вращение"])
            p=s.path/"raw_data.csv"
            with p.open("ab") as out:out.write(b"truncated,"+bytes([0xd0]))
            original=p.read_bytes()
            with self.assertWarnsRegex(UserWarning,"incomplete final record"):
                analyze_folder(s.path,size=256,hop=100,label_margin=.4)
            self.assertEqual(original,p.read_bytes())
            folder=next((s.path/"plots").iterdir())
            report=json.loads((folder/"statistics.json").read_text(encoding="utf-8"))
            self.assertFalse(report["quality"]["session_finalized"])
            self.assertEqual(set(report["states"]),{"фон","вращение"})
            anchors=report["quality"]["clock_anchors_device_s_offset_s"]
            self.assertLess(abs(anchors[0][1]-.03),.001)
            self.assertGreater(anchors[-1][1],anchors[0][1])
            features=list(records(folder/"features_recomputed.csv"))
            self.assertAlmostEqual(float(features[0]["window_center_s"]),1.275+.03,delta=.002)
            self.assertTrue(all(not r["label"] for r in features if 29<float(r["window_center_s"])<51))

    def test_clipped_window_cannot_supply_fsm_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True,size=4,hop=4)
            f=Frame(0,3,1,1,0,0,0,0,0,0,((0,32767,0,1),)+((10000,1,0,1),)*3)
            s.ingest(f.encode(),.03,"test")
            s.close()
            r=next(records(s.path/"features.csv"))
            self.assertEqual((r["valid_window"],r["rms_total_g"]),("0",""))

    def test_missing_window_ends_and_counter_wrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(tmp,{},simulated=True,size=4,hop=2)
            for seq,idx in enumerate((1,11,12,13,14)):
                f=Frame(0,3,1,1,seq,idx,idx*10000,(0xffffffff+seq)&0xffffffff,0,0,((0,1,0,1),))
                s.ingest(f.encode(),idx*.01,"test")
            s.close()
            rows=list(records(s.path/"features.csv"))
            self.assertEqual([int(r["first_index"]) for r in rows],[1,3,5,7,9,11])
            self.assertEqual([int(r["valid_window"]) for r in rows],[0,0,0,0,0,1])
            self.assertEqual(s.counts["missed_device_slots"],4)
            (s.path/"diagnostics.csv").write_text("bad\n")
            with self.assertRaisesRegex(ValueError,"diagnostics.csv"):analyze_folder(s.path)
