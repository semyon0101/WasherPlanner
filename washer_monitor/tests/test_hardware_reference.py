import math
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from python.signal_processing import analyze


class ReferenceTest(unittest.TestCase):
    def test_quantized_reference_on_xtensa(self):
        root = Path(__file__).resolve().parents[1]
        core = Path(os.environ.get("PLATFORMIO_CORE_DIR",root/".local/build-core"))
        tools = Path(os.environ.get("PLATFORMIO_PACKAGES_DIR",core/"packages"))/"toolchain-xtensa-esp32/bin"
        suffix = ".exe" if os.name=="nt" else ""
        compiler = tools/("xtensa-esp32-elf-g++"+suffix)
        if not compiler.exists():
            self.skipTest("Xtensa toolchain unavailable")
        # Extract target-compiled samples for one second per plateau at each range.
        slots = [3000*stage+i for stage in range(5) for i in range(100)] + [14999, 15000, 18025]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            entries = ",\n".join(f"referenceSample({i}, {scale})" for scale in range(4) for i in slots)
            (path/"samples.cpp").write_text('#include "reference_signal.h"\n'
                'constexpr lab::Sample samples[] __attribute__((used,section(".samples")))={'
                +entries+'};\n')
            subprocess.run([compiler,"-std=gnu++11","-I",root/"firmware/sensor/src","-c",
                            path/"samples.cpp","-o",path/"samples.o"],check=True)
            subprocess.run([tools/("xtensa-esp32-elf-objcopy"+suffix),"-O","binary","-j",".samples",
                            path/"samples.o",path/"samples.bin"],check=True)
            samples = list(struct.iter_unpack("<Hhhh",(path/"samples.bin").read_bytes()))
        for scale in range(4):
            lsb = 16384 >> scale
            batch = samples[scale*len(slots):(scale+1)*len(slots)]
            self.assertTrue(all((dt,y,z)==(0,0,lsb) for dt,x,y,z in batch))
            self.assertEqual(batch[-3:], [batch[499],batch[0],batch[125]])
            for stage,(amp,bin_index,peak) in enumerate([
                    (0,None,0),(.02,5,.01981),(.05,10,.04817),(.2,102,.18020),(.4,128,.4)]):
                cycle = [row[1]/lsb for row in batch[stage*100:(stage+1)*100]]
                hz = (0,1,2,20,25)[stage]
                for i,value in enumerate(cycle):
                    self.assertAlmostEqual(value,amp*math.sin(2*math.pi*hz*i/100),delta=.5/lsb)
                result,_,_ = analyze([(x,0,1) for x in (cycle*6)[:512]],100)
                self.assertAlmostEqual(result["rms_total_g"],amp/2**.5,delta=.0005)
                self.assertEqual(result["dominant_frequency_total_hz"], bin_index*100/512 if bin_index else None)
                self.assertAlmostEqual(result["dominant_amplitude_g"],peak,delta=.0003)
