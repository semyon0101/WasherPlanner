import os
from pathlib import Path
import subprocess
import unittest


class RadioRecoveryTest(unittest.TestCase):
    def test_completed_attempts_and_scan_cooldown(self):
        root = Path(__file__).resolve().parents[1]
        core = Path(os.environ.get("PLATFORMIO_CORE_DIR", root / ".local/build-core"))
        packages = Path(os.environ.get("PLATFORMIO_PACKAGES_DIR", core / "packages"))
        compiler = packages / "toolchain-xtensa-esp32/bin/xtensa-esp32-elf-g++"
        if os.name == "nt":
            compiler = compiler.with_suffix(".exe")
        if not compiler.exists():
            self.skipTest("Xtensa toolchain unavailable")
        source = """
#include "radio_recovery.h"
constexpr bool trace() {
    RadioRecovery policy{};
    policy = policy.scanned(0xfffffff0u);
    for (int i=0; i<7; ++i) policy = policy.completed(false);
    if (policy.shouldScan(15000)) return false;
    policy = policy.completed(true);
    policy = policy.completed(false);
    if (policy.shouldScan(15000)) return false;
    for (int i=0; i<7; ++i) policy = policy.completed(false);
    if (policy.shouldScan(20) || !policy.shouldScan(15000)) return false;
    policy = policy.scanned(15000);
    return !policy.shouldScan(30000);
}
static_assert(!callbackExpired(1999, 0) && callbackExpired(2000, 0), "late callback grace");
static_assert(callbackExpired(1984, 0xfffffff0u), "timeout across wrap");
static_assert(recoveryChannel(0, 6, 1, 1) == 6, "initial strongest AP");
static_assert(recoveryChannel(6, 6, 1, 11) == 11, "try higher matching channel");
static_assert(recoveryChannel(11, 6, 1, 0) == 1, "wrap to lower matching channel");
static_assert(trace(), "consecutive failures, cooldown and rollover");
"""
        subprocess.run([compiler, "-std=gnu++14", "-fsyntax-only", "-x", "c++",
                        "-I", root / "firmware/sensor/src", "-"], input=source,
                       text=True, check=True)
