import unittest

import numpy as np

from python.vibration import Cycle, Tracker, features, power


def signal(f, amps, rate=100.13):
    t=np.arange(512)/rate
    phase=2*np.pi*f*t
    wave=sum(a*np.sin(h*phase) for h,a in enumerate(amps,1))
    return np.column_stack((.98+.12*wave,.02+.07*wave,-.15+.03*wave))


class VibrationTests(unittest.TestCase):
    def test_stronger_second_at_multiple_speeds(self):
        for f in (4.72,8.4,12.79,16.66):
            with self.subTest(f=f):
                r,_=features(signal(f,(.23,1,.15)),100.13)
                self.assertAlmostEqual(r["candidate_hz"],f,delta=.035)
                self.assertAlmostEqual(r["max_peak_hz"],2*f,delta=.11)

    def test_single_line_and_even_only_identifiability(self):
        r,_=features(signal(7.2,(0,1)),100.13)
        self.assertNotIn("candidate_hz",r)
        # A physical 7.2 Hz rotor emitting only 2x and 4x is indistinguishable
        # from a 14.4 Hz source emitting 1x and 2x.
        r,_=features(signal(7.2,(0,1,0,.7)),100.13)
        self.assertAlmostEqual(r["candidate_hz"],14.4,delta=.03)

    def test_no_subharmonic_from_integer_division_or_close_competitors(self):
        r,_=features(signal(11.25,(1,.6)),100.13)
        self.assertAlmostEqual(r["candidate_hz"],11.25,delta=.03)
        x=signal(5.2,(1,.8))+signal(8.7,(1,.8))
        r,_=features(x,100.13)
        self.assertNotIn("candidate_hz",r)

    def test_rotation_and_gravity_offset(self):
        x=signal(9.9,(1,.8,.2))
        a,p=features(x,100.13)
        q,_=np.linalg.qr(np.random.default_rng(42).normal(size=(3,3)))
        b,s=features(x@q+[.11,-.23,.41],100.13)
        np.testing.assert_allclose(s,p,atol=1e-14)
        self.assertAlmostEqual(a["rms_g"],b["rms_g"])

    def test_interferer_can_create_false_subharmonic(self):
        # A drive at 12 Hz and an unrelated 6 Hz vibration share a harmonic grid.
        r,_=features(signal(12,(1,))+signal(6,(.35,)),100.13)
        self.assertAlmostEqual(r["candidate_hz"],6,delta=.03)

    def test_dynamic_norm_doubles_pure_tone(self):
        x=signal(8,(1,))
        self.assertAlmostEqual(np.argmax(power(x).sum(axis=1))*100.13/512,8,delta=.11)
        modulus=np.linalg.norm(x-x.mean(axis=0),axis=1)
        self.assertAlmostEqual(np.argmax(power(modulus[:,None]))*100.13/512,16,delta=.11)

    def test_gap_resets_track(self):
        tr=Tracker()
        r=dict(valid=1,rms_g=.1,candidate_hz=8,orders=2)
        for _ in range(6):
            out=tr.step(r)
        self.assertEqual(out["state"],"SPIN")
        self.assertEqual(tr.step(dict(valid=0))["state"],"UNKNOWN")
        self.assertNotIn("rpm",tr.step(r))

    def test_quiet_and_gaps_are_insufficient_for_completion(self):
        c=Cycle()
        for t in range(120):
            self.assertEqual(c.step("REST",t,.002),"UNCONFIRMED")
        for t in range(120,155):
            c.step("SPIN",t,.1)
        for t in range(155,205):
            c.step("REST",t,.002)
        c.step("UNKNOWN",205,None)
        for t in range(206,266):
            self.assertEqual(c.step("REST",t,.002),"AFTER_SPIN")
        self.assertEqual(c.step("REST",266,.002),"END_CANDIDATE")
        self.assertEqual(c.step("ACTIVE",267,.006),"UNCONFIRMED")
