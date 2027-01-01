"""Offline session authorization, simulated PCI inventory and shutdown checks."""

import hashlib
import os
import runpy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import drivers
import gp102
import gp102_session as session
import nvguard
from test_workflows import Isolated


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux session")
class SessionPolicy(Isolated):
    def test_entry_and_policy(self):
        with (
            patch.dict(os.environ, {"LD_TEST": "stub"}),
            patch("sys.argv", ["gp102_session", "invalid", "0", "bad", "bad"]),
            self.assertRaisesRegex(RuntimeError, "through the app"),
        ):
            runpy.run_module("gp102_session", run_name="__main__")
        with patch.object(session, "os", SimpleNamespace(name="nt")):
            for fn, args in [
                (session.main, ()),
                (session.switch, (0, "", "")),
                (session.supervise, ({}, 0, "", "")),
            ]:
                with self.assertRaises(OSError):
                    fn(*args)
        here = MagicMock()
        here.is_relative_to.return_value = True
        path = MagicMock()
        script = path.return_value
        script.name = "fleet.py"
        for item in (here, here.__truediv__.return_value, script):
            item.is_symlink.return_value = False
            item.lstat.return_value = SimpleNamespace(st_uid=0, st_mode=0o700)
        with (
            patch.dict(os.environ, {"SUDO_UID": "1000"}),
            patch.object(session, "HERE", here),
            patch.object(session, "Path", path),
            patch.object(session.os, "geteuid", return_value=0),
            patch.object(session, "verify_installation") as check,
            patch.object(session, "cards", return_value={"lab": "demo"}),
            patch.object(session, "supervise") as supervise,
            patch.object(session, "switch") as switch,
        ):
            for mode in ["supervise", "switch", "unknown"]:
                with patch(
                    "sys.argv", ["fixture", mode, "1000", "/fixture/fleet.py", "a" * 32]
                ):
                    if mode == "unknown":
                        with self.assertRaisesRegex(RuntimeError, "Invalid runner"):
                            session.main()
                    else:
                        session.main()
            self.assertEqual(check.call_count, 2)
            supervise.assert_called_once_with(
                {"lab": "demo"}, 1000, "/fixture/fleet.py", "a" * 32
            )
            switch.assert_called_once_with(1000, "/fixture/fleet.py", "a" * 32)

    def test_pci_and_unit(self):
        for idx, (vendor, kind) in enumerate(
            [("0x10de", "03"), ("0x1002", "03"), ("0x1002", "01")]
        ):
            p = self.home / f"0000:00:0{idx}.0"
            p.mkdir()
            for name, value in [
                ("class", "0x" + kind),
                ("vendor", vendor),
                ("device", "0x1b06"),
            ]:
                (p / name).write_text(value)
        self.assertEqual(session.cards(self.home), {"0000:00:00.0": "0x1b06"})
        self.assertEqual(len(drivers.bindings(self.home)), 2)
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(session.active("display-manager"))

    def test_firmware_tree_integrity(self):
        module = self.home / "nvidia_rs.ko"
        module.write_bytes(b"dummy")
        (self.home / "SOURCE").write_text(gp102.REV + "\n" + nvguard.sha(module))
        launcher = self.home / gp102.LAUNCH
        launcher.touch()
        with self.assertRaisesRegex(RuntimeError, "Launcher"):
            session.verify_installation(self.home)
        fw = self.home / "fw"
        fw.mkdir()
        (fw / "folder").mkdir()
        (fw / "card").write_bytes(b"data")
        original = hashlib.file_digest

        def digest(stream, algorithm):
            if stream.name == str(launcher):
                return SimpleNamespace(
                    hexdigest=lambda: nvguard.FIXES[
                        "00666552b7d841739785321732b0c8c7496aa13dd83f3810243c9fb11c83d803"
                    ]
                )
            return original(stream, algorithm)

        original_stat = Path.lstat

        def stat(p):
            info = original_stat(p)
            return SimpleNamespace(st_mode=info.st_mode, st_uid=0)

        with (
            patch.object(session.hashlib, "file_digest", side_effect=digest),
            patch.object(Path, "lstat", stat),
            self.assertRaisesRegex(RuntimeError, "Firmware integrity"),
        ):
            session.verify_installation(self.home)

    def test_fake_sensors_and_forced_shutdown(self):
        lib = MagicMock()
        for method in [
            "Init_v2",
            "Shutdown",
            "DeviceGetHandleByIndex_v2",
            "DeviceGetHandleByPciBusId_v2",
            "DeviceSetPowerManagementLimit",
            "DeviceSetFanSpeed_v2",
        ]:
            getattr(lib, "nvml" + method).return_value = 0

        def value(n):
            def write(*args):
                args[-1]._obj.value = n
                return 0

            return write

        lib.nvmlDeviceGetPowerManagementLimit.side_effect = value(70000)
        lib.nvmlDeviceGetNumFans.side_effect = value(2)
        lib.nvmlDeviceGetTemperature.side_effect = value(50)
        names = iter([b"1660 Ti", b"1060 6GB"])

        def name(_handle, buf, _size):
            buf.value = next(names)
            return 0

        lib.nvmlDeviceGetName.side_effect = name
        lib.cuInit.return_value = lib.cuCtxCreate_v2.return_value = (
            lib.cuCtxDestroy_v2.return_value
        ) = 0
        with (
            patch(
                "pwd.getpwuid",
                return_value=SimpleNamespace(pw_dir=str(self.home), pw_name="demo", pw_gid=10),
            ),
            patch("os.getgrouplist", return_value=[10]),
            patch.object(session.ct, "CDLL", return_value=lib),
            patch("subprocess.Popen") as proc,
            patch("os.killpg") as signal,
            patch("time.sleep", side_effect=RuntimeError("cancel")),
        ):
            proc.return_value.poll.return_value = 0
            proc.return_value.returncode = 0
            session.supervise({"a": "0x2182"}, 10, "fixture", "test")
            self.assertEqual(lib.nvmlDeviceSetFanSpeed_v2.call_count, 2)
            signal.assert_not_called()
            proc.return_value.poll.return_value = None
            proc.return_value.wait.side_effect = [session.sp.TimeoutExpired("demo", 5), 0]
            with self.assertRaisesRegex(RuntimeError, "cancel"):
                session.supervise({"b": "0x1c03"}, 10, "fixture", "test")
            self.assertEqual(signal.call_count, 2)
            lib.cuCtxDestroy_v2.assert_called_once()
            self.assertEqual(lib.nvmlShutdown.call_count, 2)
