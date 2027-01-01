"""Offline regression cases. Never launch an external program."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import devices
import fleet
import gpu_guard
import optimizer
import releases
import suite_link


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(temp)
        self.enterContext(patch.object(fleet, "HOME", self.home))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))

    def test_bad_timestamp(self):
        with patch.object(fleet.time, "time", return_value=100):
            for stamp in (10**500, None, 101, True, float("nan"), 88, -1):
                self.assertFalse(
                    fleet.is_fresh({"id": "s"}, {"id": "s", "active": [], "at": stamp})
                )
            self.assertTrue(fleet.is_fresh({"id": "s"}, {"id": "s", "active": [], "at": 99}))

    def test_missing_controller_cannot_authorize(self):
        with (
            patch.object(fleet, "synchronize", return_value={}),
            patch.object(optimizer, "inventory", side_effect=AssertionError),
        ):
            fleet.save("cluster.json", {"configured": True})
            with self.assertRaises(ValueError):
                optimizer.execute({"task": "apply"})

    def test_ambiguous_revision(self):
        for bad in (True, 1.0, "1", None):
            with self.assertRaises(ValueError):
                optimizer.authorize(
                    {"master": "demo", "revision": 1}, {"master": "demo", "revision": bad}
                )

    def test_unavailable_preferences_defer(self):
        for bad in ([], {"ai": "false"}, {"ai": 1}, None):
            fleet.save(suite_link.PREFS, bad)
            with self.assertRaisesRegex(RuntimeError, "reservation"):
                fleet.check_shared_gpu()

    def test_refuse_device_alias(self):
        for value in ("../ssh", "-A", "foo.cmd", "cmd.exe", "", "ssh -V", r"X:\bin\scp.exe"):
            with self.assertRaises(ValueError):
                releases.system_tool(value)

    def test_trusted_lookup_ignores_path(self):
        tool = "tasklist.exe" if fleet.WIN else "systemctl"
        (self.home / tool).write_bytes(b"dummy")
        with patch.dict("os.environ", PATH=str(self.home), SystemRoot=str(self.home)):
            actual = Path(releases.system_tool(tool))
            self.assertTrue(actual.is_absolute())
            self.assertNotEqual(actual.parent, self.home)

    def test_duplicate_after_controller_change(self):
        session = suite_link.Session()
        req = {
            "id": "demo",
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "ui_navigate", "arguments": {"route": "help"}},
        }
        session.rpc(req)
        again = json.loads(json.dumps(req))
        again["params"]["arguments"]["route"] = "overview"
        self.assertTrue(session.rpc(again)["result"]["isError"])
        self.assertEqual(session.run("ui-current", {})["route"], "help")

    def test_malformed_sample_series(self):
        for series in (None, False, 2, {}, [], [None]):
            guard = gpu_guard.Guard(128, 75, 10, 2)
            self.assertFalse(guard.acquire("job", "gpu", series, 1, 128, True))
            self.assertIsNone(guard.owner)

    def test_unknown_ssh_command(self):
        with self.assertRaises(ValueError):
            devices.invoke(["unexpected", "demo"])
