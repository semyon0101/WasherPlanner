import math
import unittest
from python.signal_processing import analyze

class SpectrumTest(unittest.TestCase):
    def test_centered_sine(self):
        axes = [(2+0.4*math.sin(2*math.pi*16*i/512),0,1) for i in range(512)]
        f, _, _ = analyze(axes,100)
        self.assertAlmostEqual(f["rms_total_g"],0.4/math.sqrt(2))
        self.assertAlmostEqual(f["dominant_amplitude_g"],0.4,places=5)
        self.assertEqual(f["dominant_frequency_total_hz"],3.125)

    def test_between_bins(self):
        axes = [(math.sin(2*math.pi*1.83*i/100),0.1*math.sin(2*math.pi*20*i/100),1) for i in range(512)]
        f, _, _ = analyze(axes,100)
        self.assertLess(abs(f["dominant_frequency_total_hz"]-1.83),100/512)
        self.assertLess(abs(f["dominant_frequency_y_hz"]-20),100/512)
        self.assertGreater(f["dominant_amplitude_g"],0.84)
