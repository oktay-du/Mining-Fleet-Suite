import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import devices
import drivers
import fleet
import gp102
import gp102_session as session
import nvguard


class GP102(unittest.TestCase):
    def test_selection_precedes_old_module(self):
        with (
            patch.object(drivers.platform, "system", return_value="Linux"),
            patch.object(drivers, "bindings", return_value=[{"GPU": "GTX 1080 Ti"}]),
            patch.object(drivers, "ready", return_value=True),
            patch.object(gp102, "install", return_value="GP102") as build,
        ):
            self.assertEqual(drivers.install(), "GP102")
            build.assert_called_once()

    def test_arbitrary_bdf_and_extra_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def add(bdf, device):
                d = root / bdf
                d.mkdir()
                for name, value in (
                    ("class", "0x030000"),
                    ("vendor", "0x10de"),
                    ("device", device),
                ):
                    (d / name).write_text(value)

            add("0000-81-00.0", "0x1b06")
            self.assertEqual(len(session.cards(root)), 1)
            add("0000-42-00.0", "0x2182")
            args = session.launch_args(session.cards(root))
            self.assertIn("0=0000-42-00.0", args)
            self.assertIn("1=0000-81-00.0", args)
            add("0000-85-00.0", "0x1c03")
            with self.assertRaises(RuntimeError):
                session.cards(root)

    def test_firmware_integrity_and_missing_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertNotEqual(gp102.firmware_hash(root), gp102.FW_HASH)
            with self.assertRaises(ValueError):
                gp102.extract(root, root, root / "missing", None)
            (root / "wrong.fw").write_bytes(b"corrupt")
            self.assertNotEqual(gp102.firmware_hash(root), gp102.FW_HASH)

    def test_quantus_uses_user_account_and_cap(self):
        c = dict(
            fleet.EXAMPLE,
            account="testaccount",
            worker="testworker",
            gpu_pool="quantus.unmineable.com:4444",
            quantus_kernel=1,
            max_temp=82,
        )
        with patch.object(fleet, "WIN", False):
            selected = fleet.selected(c, "gp102")
            flags = fleet.plan(selected)[1]["srb"]
            self.assertIn("testaccount.testworker", flags)
            self.assertIn("stratum+ssl://quantus.unmineable.com:4444", flags)
            self.assertNotIn("--gpu-kernel", flags)
            self.assertFalse(selected["cpu"])
            self.assertEqual(selected["max_temp"], 75)
            self.assertEqual(c["max_temp"], 82)
            with self.assertRaises(ValueError):
                fleet.selected(dict(c, algorithm="different"), "gp102")

    def test_patch_and_distribution(self):
        self.assertEqual(
            nvguard.sha(nvguard.PATCH),
            "825e5c93691d480f7efe44db84212283f47bd8ea798b5466aa805afa76e0dd8c",
        )
        for f in ("gp102.py", "gp102_session.py", "nvguard.py", "rmapi-3827.patch"):
            self.assertIn(f, devices.PACKAGE)
        with self.assertRaises(ValueError):
            nvguard.fixed(Path(__file__), None)

    def test_log_rotation(self):
        self.assertIn("maxsize 6M", nvguard.bounded_rules("{\n\tweekly\n}"))
        self.assertIn("OnUnitActiveSec=5min", nvguard.TIMER)
        self.assertNotIn("--force", nvguard.SERVICE)
        with patch.object(nvguard, "sha", return_value="custom"):
            self.assertNotIn("rotate", nvguard.log_guard(None))
