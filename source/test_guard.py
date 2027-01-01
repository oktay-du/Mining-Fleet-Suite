"""Synthetic telemetry, isolated permissions, and no actual GPU requests."""

import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dashboard
import fleet
import gpu_guard
import matrix_updater
import optimizer
import releases
import suite_link
import suite_ui
from test_safety import fixture


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.clock = 10
        self.a = gpu_guard.Sample("slot-a", 10, 512, 65, "ac", True)
        self.b = replace(self.a, device="slot-b")
        self.guard = gpu_guard.Guard(128, 75, 5, 2)

    def request(self, job="one", samples=None, reserved: object = True):
        return self.guard.acquire(
            job,
            "slot-a",
            [self.a, self.b] if samples is None else samples,
            self.clock,
            384,
            reserved,
        )

    def test_invalid_start_series(self):
        for values in ([], [self.b], [self.a, self.a], [None]):
            self.assertFalse(self.request(samples=values))
        for kwargs in (
            dict(at=2),
            dict(at=11),
            dict(free_mib=511),
            dict(free_mib=None),
            dict(idle=False),
            dict(idle=None),
            dict(temperature=75),
            dict(temperature=None),
            dict(temperature=float("nan")),
            dict(temperature=10**500),
            dict(power="unknown"),
        ):
            with self.subTest(change=next(iter(kwargs))):
                self.assertFalse(self.request(samples=[replace(self.a, **kwargs)]))
        for value in (None, False, "true", 1):
            self.assertFalse(self.request(reserved=value))
        self.assertIsNone(self.guard.owner)

    def test_reordered_and_busy(self):
        self.assertTrue(self.request(samples=[self.b, self.a]))
        self.assertEqual(self.guard.device, "slot-a")
        self.assertFalse(self.request("small"))
        self.assertFalse(self.request("exclusive"))
        self.assertFalse(self.guard.cancel("foreign"))
        self.assertEqual(self.guard.state, "running")
        self.assertTrue(self.guard.observe("one", replace(self.a, at=11, free_mib=128), 11))
        self.assertFalse(self.guard.observe("one", replace(self.a, at=12, free_mib=127), 12))
        self.assertEqual(self.guard.state, "stopping")

    def test_stop_and_requeue(self):
        self.assertTrue(self.request())
        self.assertTrue(self.guard.cancel("one"))
        self.assertFalse(self.guard.release("one", replace(self.a, at=11, idle=False), 11))
        self.assertFalse(self.guard.release("other", replace(self.a, at=12), 12))
        self.assertTrue(self.guard.release("one", replace(self.a, at=13), 13))
        self.clock = 17
        self.assertFalse(self.request("queued", [replace(self.a, at=17)]))
        self.clock = 18
        self.assertFalse(self.request("one", [replace(self.a, at=18)]))
        self.assertTrue(self.request("queued", [replace(self.a, at=18)]))

    def test_fails_closed(self):
        for change in (
            dict(temperature=None),
            dict(temperature=75),
            dict(power="battery"),
            dict(at=9),
            dict(free_mib=None),
            dict(device="slot-b"),
        ):
            self.setUp()
            self.assertTrue(self.request())
            sample = replace(replace(self.a, at=11), **change)
            self.assertFalse(self.guard.observe("one", sample, 11))
            self.assertEqual(self.guard.state, "stopping")
            self.assertFalse(self.request("other"))


class SimulatedTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(fleet, "HOME", Path(temp)))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.enterContext(patch.object(fleet.socket, "gethostname", return_value="test"))
        self.enterContext(patch.object(fleet, "boot_identity", return_value="boot"))

    def test_shared_reservation_is_required(self):
        fleet.save(suite_link.PREFS, {"ai": True})
        with (
            patch.object(fleet, "check_external", side_effect=AssertionError),
            self.assertRaisesRegex(RuntimeError, "reservation"),
        ):
            fleet.gpu_benchmark()
        with (
            fleet.lock("runner"),
            patch.object(suite_link, "local", side_effect=AssertionError),
            self.assertRaises(RuntimeError),
        ):
            suite_link.model("model-answer", "test")
        self.assertFalse(suite_link.Session().run("capabilities", {})["shared_gpu_reservation"])

    def test_disconnected_and_duplicate(self):
        fleet.save(suite_link.PREFS, {"ai": True, "mcp_ai": True})
        with patch.object(suite_link, "local", side_effect=OSError("timeout")) as fake:
            a = suite_link.Session()
            req = {
                "jsonrpc": "2.0",
                "id": "x",
                "method": "tools/call",
                "params": {"name": "model_answer", "arguments": {"text": "test"}},
            }
            for _ in range(2):
                self.assertTrue(a.rpc(req)["result"]["isError"])
            fake.assert_called_once()

    def test_repair_requires_new_controller(self):
        with self.assertRaises(ValueError):
            optimizer.authorize({}, {"master": "test", "revision": 4})
        with self.assertRaises(ValueError):
            optimizer.authorize(
                {"master": "new", "revision": 5}, {"master": "test", "revision": 4}
            )

    def test_command_parity(self):
        fleet.save("control.json", {"id": "a"})
        fleet.save("live.json", {"id": "a", "active": ["test"], "at": 20})
        with (
            patch.object(fleet.time, "time", return_value=21),
            patch.object(fleet, "autopath", return_value=fleet.HOME / "absent"),
        ):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                suite_link.main(["fleet-status"])
            data = json.loads(out.getvalue())["data"]
            result = suite_link.Session().rpc(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "fleet_status"},
                }
            )
            self.assertEqual(data, json.loads(result["result"]["content"][0]["text"]))
            self.assertEqual(data["processes"], len(fleet.status()["active"]))
            self.assertEqual(data, suite_link.Session().run("fleet-status", {}))

    def test_startup_remains_off(self):
        fleet.save("control.json", {"pause": "manual"})
        with patch.object(fleet, "autopath", return_value=fleet.HOME / "control.json"):
            for name in ("overview", "settings.mining", "settings.general"):
                suite_link.save_pref("start_view", name)
                fleet.configure(
                    dict(fleet.EXAMPLE, worker="demo", account="example", threads=1)
                )
                self.assertEqual(fleet.start(), {"skipped": True})
                self.assertEqual(fleet.read("control.json", {})["pause"], "manual")

    def test_device_declines(self):
        app = Mock()
        app.selected.return_value = "demo"
        app.dialog.askyesno.return_value = False
        for action in (
            "auto-on",
            "auto-off",
            "disable",
            "update",
            "install",
            "reboot",
            "start",
        ):
            dashboard.App.command(app, action)
        app.dispatch.assert_not_called()
        self.assertEqual(app.dialog.askyesno.call_count, 7)

    def test_keyboard_back(self):
        n = Mock()
        n.stack = ["overview", "help"]
        n.app.dialog.cancel.return_value = True
        self.assertEqual(suite_ui.Navigation.prev(n), "break")
        self.assertEqual(n.stack, ["overview", "help"])
        n.app.dialog.cancel.return_value = False
        suite_ui.Navigation.prev(n)
        self.assertEqual(n.stack, ["overview"])
        n.open.assert_called_once_with("overview")

    def test_redirect_policy(self):
        for bad in (
            "http://github.com/test",
            "https://github.com.example.org/test",
            "file:///test",
            "https://name@github.com/test",
        ):
            with self.assertRaises(ValueError):
                releases.ReleaseRedirect().redirect_request(
                    Mock(), Mock(), 302, "", Mock(), bad
                )
        releases.check_source("https://github.com/test")

    def test_matrix_layout(self):
        n = Mock()
        n.cfg = {"large": True, "matrix": True, "high": False, "reduce": True}
        n.back.winfo_reqheight.return_value = 70
        n.buttons = {}
        n.small = False
        suite_ui.Navigation.resize(n, SimpleNamespace(width=930, height=610))
        self.assertTrue(n.small)
        n.canvas.winfo_height.return_value = 200
        n.frame = 0
        suite_ui.Navigation.pulse(n)
        self.assertEqual(n.frame, 0)
        n.cfg["reduce"] = False
        n.app.busy = set()
        suite_ui.Navigation.pulse(n)
        self.assertEqual(n.frame, 1)

    def test_package_refuses_extra_executable(self):
        self.enterContext(
            patch.object(
                matrix_updater, "LAYOUT", matrix_updater.layout_hash([matrix_updater.EXE])
            )
        )
        app = fleet.HOME / "package"
        app.mkdir()
        (app / matrix_updater.EXE).write_bytes(fixture())
        helper = app / "_internal" / "extra.exe"
        helper.parent.mkdir()
        helper.write_bytes(fixture())
        with self.assertRaises(ValueError):
            matrix_updater.pack(app, fleet.HOME / "reject.zip")
        helper.unlink()
        matrix_updater.pack(app, fleet.HOME / "accepted.zip")

    def test_unsorted_inventory(self):
        a = {"name": "same", "bus": "b", "code": "fake", "vendor": "fake"}
        b = dict(a, bus="a")
        with (
            patch.object(optimizer, "cards", side_effect=[[a, b], [b, a], [a, a]]),
            patch.object(optimizer, "app_path", return_value=fleet.HOME / "app"),
            patch.object(fleet, "autopath", return_value=fleet.HOME / "auto"),
            patch.object(fleet, "WIN", True),
            patch.object(optimizer.platform, "system", return_value="Windows"),
            patch.object(optimizer.platform, "release", return_value="fixture"),
            patch.object(optimizer.platform, "machine", return_value="x64"),
            patch.object(optimizer.drivers, "MARKER", fleet.HOME / "marker"),
            patch.object(optimizer.gp102, "OBJ", fleet.HOME / "absent"),
        ):
            self.assertEqual(
                optimizer.inventory()["fingerprint"], optimizer.inventory()["fingerprint"]
            )
            with self.assertRaises(ValueError):
                optimizer.inventory()

    def test_foreign_process_not_stopped(self):
        own = Mock()
        own.poll.return_value = None
        other = Mock()
        fleet.shutdown({"own": own})
        own.terminate.assert_called_once()
        other.terminate.assert_not_called()

    def test_bad_architecture_and_interrupted_fetch(self):
        root = fleet.HOME
        package = root / "sample.zip"
        with zipfile.ZipFile(package, "w") as z:
            z.writestr(releases.binary("xmrig"), fixture(0x14C))
        with self.assertRaises(ValueError):
            releases.unpack(package, root / releases.binary("xmrig"))
        folder = root / "bin"
        folder.mkdir()
        dest = folder / releases.binary("xmrig")
        dest.write_bytes(b"previous")
        asset = dict(
            name="fake.zip",
            digest="sha256:" + "a" * 64,
            size=50,
            browser_download_url="offline",
        )
        with (
            patch.object(releases, "latest", return_value=("1", asset)),
            patch.object(releases, "fetch", return_value=io.BytesIO(b"short")),
            self.assertRaises(ValueError),
        ):
            releases.refresh(folder, ["xmrig"], True)
        self.assertEqual(dest.read_bytes(), b"previous")
