import unittest
from python.protocol import decode

class WireTest(unittest.TestCase):
    fixture = bytes.fromhex(
        "574c 02 01 00 03 4000 "
        "0100000000000000 0200000000000000 03000000 "
        "0400000000000000 0500000000000000 "
        "06000000 07000000 08000000 0000 0080 ffff ff7f"
    )

    def test_known_frame(self):
        frame = decode(self.fixture)
        self.assertEqual(frame.samples, ((0, -32768, -1, 32767),))
        self.assertEqual((frame.sensor, frame.boot, frame.seq, frame.index, frame.us), (1, 2, 3, 4, 5))
        self.assertEqual((frame.missed, frame.errors, frame.dropped), (6, 7, 8))

    def test_reject_corruption(self):
        for payload in [self.fixture[:-1], self.fixture+b'x', self.fixture[:2]+b'\x01'+self.fixture[3:],
                        self.fixture[:3]+b'\x00'+self.fixture[4:]]:
            with self.assertRaises(ValueError):
                decode(payload)
