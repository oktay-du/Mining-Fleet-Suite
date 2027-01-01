import unittest

import desktop
import fleet


class MeasurementTests(unittest.TestCase):
    def test_ui_verification_is_explicit(self):
        desktop.verify_ui(True, "fixture")
        with self.assertRaisesRegex(RuntimeError, "fixture"):
            desktop.verify_ui(False, "fixture")

    def test_launchers_use_quoted_relative_paths(self):
        launchers = list((fleet.ROOT / "launch").glob("*.cmd"))
        self.assertEqual(len(launchers), 20)
        for launcher in launchers:
            lines = launcher.read_text(encoding="utf8").splitlines()
            self.assertIn('cd /d "%~dp0.." || exit /b 1', lines)
            (command,) = [line for line in lines if '"%CD%\\' in line]
            if "start314.py" in command:
                self.assertIn('set "PYTHON_JIT=1"', lines[: lines.index(command)])
                self.assertIn('py -3.14 -P -s -S -B "%CD%\\start314.py"', command)
            else:
                self.assertIn('"%CD%\\Windows-Setup.ps1"', command)
            simulated = command.replace("%CD%", "C:\\Test & ü")
            self.assertIn('"C:\\Test & ü', simulated)

    def test_rates(self):
        for scale, unit in enumerate(("", "k", "M", "G", "T")):
            self.assertEqual(fleet.rates(f"total: 1.25 {unit}H/s"), 1.25 * 1000**scale)

    def test_malformed_rates_are_not_measurements(self):
        for raw in ("", " ", "NaN", "1..0", "..", "1.2.3", "0" * 200 + "1" * 400):
            self.assertIsNone(fleet.rates(f"total: {raw} MH/s"))
