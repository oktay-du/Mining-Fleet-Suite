"""Synthetic profile, dashboard and updater interactions."""

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import console
import desktop
import devices
import fleet
import matrix_updater as up
import syncmesh as mesh


def mapping(value: object) -> dict:
    if not isinstance(value, dict):
        raise AssertionError("Expected structured response")
    return value


class Isolated(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(fleet, "HOME", self.home))
        self.enterContext(patch.object(fleet, "WIN", False))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.out = self.enterContext(patch("sys.stdout", new=io.StringIO()))
        self.enterContext(patch("sys.stderr", new=io.StringIO()))
        self.cfg = dict(fleet.EXAMPLE, worker="lab", account="example", threads=1, gpu="off")
        fleet.save("config.json", self.cfg)

    def cli(self, *args):
        with patch.object(sys, "argv", ["fleet", *args]):
            fleet.main()


class Interface(Isolated):
    @unittest.skipUnless(
        os.environ.get("DISPLAY") and sys.platform.startswith("linux"), "Tk display required"
    )
    def test_widget_lifecycle(self):
        import tkinter as tk

        import i18n
        import suite_ui

        original = tk.Tk.destroy

        def cleanup(root):
            for job in root.tk.splitlist(root.tk.call("after", "info")):
                root.after_cancel(job)
            original(root)

        self.enterContext(patch.object(tk.Tk, "destroy", cleanup))
        for code in ("en", "ar"):
            with (
                self.subTest(language=code),
                patch.object(i18n, "LANGUAGE", code),
                patch.object(i18n, "MESSAGES", i18n.load(code)),
                patch.object(suite_ui, "LANGUAGE", code),
            ):
                desktop.check_ui(code, 2, large=True, reduced=True)
        self.assertEqual(fleet.config(), self.cfg)
        with self.assertRaisesRegex(RuntimeError, "test stage"):
            desktop.verify_ui(False, "test stage")

    def test_dashboard_rates_and_staleness(self):
        from dashboard import summary

        info: dict = dict(
            active=["xmrig", "mining-gpu", "mining-gpu-tu116"],
            worker="lab",
            autostart=True,
            stats={},
        )
        for key, rate in zip(info["active"], [100, 1e6, 2e6], strict=True):
            info["stats"][key] = dict(hs=rate, measured=10, accepted=3, rejected=1)
        with patch("time.time", return_value=100):
            self.assertEqual(
                summary(info)[1:5], ("XMR + GPU + GPU2", "100 H/s", "3.00 MH/s", "9 / 3")
            )
        with patch("time.time", return_value=101):
            self.assertEqual(summary(info)[2:4], ("—", "—"))
        self.assertEqual(summary({"error": "offline"})[0], "—")
        self.assertIn("!", summary(dict(info, host="lab", error="offline"))[1])

    def test_dashboard_confirmation_and_busy_state(self):
        import dashboard

        app = MagicMock()
        app.selected.return_value = dashboard.LOCAL
        app.dialog.askyesno.return_value = False
        for action in [
            "start",
            "light",
            "install",
            "reboot",
            "remove",
            "node-start",
            "update",
            "auto-on",
        ]:
            dashboard.App.command(app, action)
        app.dispatch.assert_not_called()
        app.dialog.askyesno.return_value = True
        dashboard.App.command(app, "start")
        app.dispatch.assert_called_once_with(dashboard.LOCAL, "start")
        app.busy = {"lab"}
        dashboard.App.dispatch(app, "lab", "update")
        app.async_call.assert_not_called()
        dashboard.App.dispatch(app, "lab", "stop")
        with patch.object(devices, "remote", return_value="ok") as remote:
            self.assertEqual(app.async_call.call_args.args[1](), "ok")
            remote.assert_called_once_with("lab", "stop", None)

    def test_controller_lost_before_execution(self):
        import dashboard

        app = MagicMock()
        app.busy = set()
        fleet.save("cluster.json", {"member": "lab"})
        dashboard.App.dispatch(app, "lab", "auto-on")
        app.dialog.showerror.assert_called_once()
        fleet.save("group-cache.json", {"master": "lab"})
        dashboard.App.dispatch(app, "lab", "auto-on")
        with (
            patch.object(fleet, "synchronize", return_value={"role": "Client"}),
            patch.object(devices, "remote") as remote,
            self.assertRaises(ValueError),
        ):
            app.async_call.call_args.args[1]()
        remote.assert_not_called()

    def test_refresh_keeps_last_state_and_error(self):
        import status_board

        fleet.save("cluster.json", {"member": "lab"})
        local = {
            "group": {"role": "Client", "master": "x", "revision": 4},
            "pause": "off",
            "autostart": False,
        }
        with (
            patch.object(fleet, "synchronize", side_effect=OSError("offline")),
            patch.object(fleet, "status", return_value=local),
        ):
            self.assertEqual(status_board.local_status(), dict(local, sync_error="offline"))

    def test_cli_read_paths(self):
        self.cli("--version")
        self.assertIn("Mining Fleet Suite", self.out.getvalue())
        with patch("suite_link.main") as main:
            self.cli("--mcp")
            self.cli("--cli")
            self.cli("--cli", "capabilities")
            self.assertEqual(
                main.call_args_list, [call(["mcp"]), call(["commands"]), call(["capabilities"])]
            )
        with (
            patch("sys.stdin", io.StringIO('{"worker":"lab"}')),
            patch.object(fleet, "action", return_value={}) as action,
        ):
            self.cli("configure")
            action.assert_called_once_with("configure", {"worker": "lab"})
        for arg in ("node-add", "run", "init"):
            with self.assertRaises(SystemExit) as ctx:
                self.cli(arg)
            self.assertEqual(ctx.exception.code, 2)

    def test_declined_initialization_and_benchmark(self):
        (self.home / "config.json").unlink()
        with patch("builtins.input", side_effect=["example", "no"]):
            self.cli("init")
        self.assertFalse((self.home / "config.json").exists())
        fleet.save("config.json", self.cfg)
        with (
            patch("builtins.input", return_value="no"),
            patch.object(fleet, "gpu_benchmark") as bench,
        ):
            self.cli("gpu-bench")
            bench.assert_not_called()
        with patch.object(fleet, "benchmark", return_value={}) as cpu:
            self.cli("bench", "1,2", "--seconds", "30")
            cpu.assert_called_once_with([1, 2], 30)

    def test_console_decline_and_retry(self):
        with (
            patch("builtins.input", side_effect=["?", "u", "n", "1", "4", "q"]),
            patch.object(
                fleet, "action", side_effect=[RuntimeError("offline"), {"ready": False}]
            ) as action,
        ):
            console.main()
        self.assertEqual(action.call_args_list, [call("sync"), call("node-status")])
        self.assertIn("offline", self.out.getvalue())
        self.assertIn("ready", self.out.getvalue())

    def test_console_control_changed(self):
        with (
            patch.object(fleet, "synchronize", return_value={"role": "Client"}),
            self.assertRaises(ValueError),
        ):
            console.execute("edit")
        with (
            patch.object(fleet, "synchronize", return_value={"role": "Master"}) as sync,
            patch("builtins.input", side_effect=[""] * len(mesh.FIELDS) + ["YES"]),
            self.assertRaisesRegex(RuntimeError, "State changed"),
        ):
            console.edit()
        sync.assert_called_once_with()

    def test_updater_menu_paths_and_no_shortcut_on_rollback(self):
        root = self.home / up.NAME
        root.mkdir()
        (root / up.MARK).touch()
        other = self.home / "new ü"
        with (
            patch.object(up, "DEFAULT", root),
            patch(
                "builtins.input",
                side_effect=[
                    "4",
                    "relative",
                    "6",
                    str(root),
                    "5",
                    "6",
                    str(other),
                    "5",
                    "2",
                    "10",
                    "7",
                    "0",
                ],
            ),
            patch.object(up, "change", return_value=True) as change,
            patch.object(up, "shortcuts") as links,
        ):
            up.menu(root)
        self.assertEqual(
            change.call_args_list, [call(other / up.NAME, False), call(root, True)]
        )
        links.assert_called_once_with(other / up.NAME)
        self.assertIn("Separate destination", self.out.getvalue())

    def test_updater_modes(self):
        for flag, func in [
            ("--self-test", "inspect"),
            ("--check", "plan"),
            ("--rollback", "change"),
            ("", "menu"),
        ]:
            with (
                patch("sys.argv", ["up", "--root", str(self.home)] + ([flag] if flag else [])),
                patch.object(up, func, return_value=[]) as op,
            ):
                up.main()
                op.assert_called_once()
        with patch("sys.argv", ["up", "--version"]):
            up.main()
        self.assertIn(up.VERSION, self.out.getvalue())


class SettingsWorkflow(Isolated):
    def setUp(self):
        super().setUp()
        import gpu_panel

        self.settings = gpu_panel.Settings
        self.view = MagicMock()
        self.view.host = "lab"
        self.view.hosts = ["lab", "next"]
        self.view.generation = 0
        self.view.app.busy = set()
        self.view.profile = False
        self.view.dirty.return_value = False
        self.info = dict(
            host="lab",
            os="Linux",
            managed=["demo"],
            temp=70,
            boot="nvidia",
            legacy=False,
            config=self.cfg,
        )
        self.view.data = self.info

    def test_old_response_cannot_replace_new_target(self):
        v = self.view
        self.settings.targets(v, {"lab": {"host": "lab-device"}, "next": {}})
        self.assertEqual(
            v.combo.configure.call_args.kwargs["values"][0], "lab   ·   lab-device"
        )
        self.settings.select(v, "lab")
        older, request = v.app.request_settings.call_args.args[2:]
        with patch("optimizer.send") as send:
            request()
            send.assert_called_once_with("lab", "read")
        self.settings.select(v, "next")
        latest = v.app.request_settings.call_args.args[2]
        older(self.info, None)
        v.draw.assert_not_called()
        latest(None, "offline")
        v.note.configure.assert_called_with(text="offline")
        self.assertIsNone(v.data)
        self.settings.select(v, "lab")
        v.app.request_settings.call_args.args[2](self.info, None)
        v.draw.assert_called_once_with(self.info)

    def test_unsaved_profile_cancel_and_reload(self):
        v = self.view
        v.profile = True
        v.dirty.return_value = True
        v.app.dialog.askyesno.return_value = False
        self.settings.select(v, "next")
        self.assertEqual(v.host, "lab")
        v.app.request_settings.assert_not_called()
        v.app.dialog.askyesno.return_value = True
        self.settings.select(v, "next")
        v.app.request_settings.call_args.args[2](dict(self.info, legacy=True), None)
        v.app.edit.assert_not_called()
        self.settings.select(v, "lab")
        v.app.request_settings.call_args.args[2](self.info, None)
        v.app.edit.assert_called_once_with("lab", self.info, v.body)

    def test_new_draft_survives_save_callback(self):
        v = self.view
        v.profile = True
        worker = MagicMock()
        worker.get.return_value = "old"
        v.fields = {"worker": worker}
        self.settings.submit(v, "lab", self.info, "configure", config=self.cfg)
        self.assertIn("lab", v.app.busy)
        self.settings.submit(v, "lab", self.info, "configure")
        v.app.async_call.assert_called_once()
        done, request = v.app.async_call.call_args.args
        with patch("optimizer.send") as send:
            request()
            send.assert_called_once_with("lab", "configure", self.info, config=self.cfg)
        worker.get.return_value = "new"
        done("ok", None)
        self.assertFalse(v.app.busy)
        v.select.assert_not_called()
        self.assertEqual(worker.get(), "new")
        v.app.refresh.assert_called_once()

    def test_failed_save_unlocks_and_keeps_form(self):
        v = self.view
        self.settings.submit(v, "lab", self.info, "apply")
        v.app.async_call.call_args.args[0](None, "stale")
        self.assertFalse(v.app.busy)
        v.app.dialog.showerror.assert_called_once_with("lab", "stale", parent=v)
        v.select.assert_not_called()

    def test_restart_requires_explicit_choice(self):
        v = self.view
        v.boot.get.return_value = "nvidia_rs"
        v.temp.get.return_value = "65"
        v.app.dialog.askyesnocancel.return_value = None
        self.settings.apply(v, self.info)
        v.submit.assert_not_called()
        v.app.dialog.askyesnocancel.return_value = False
        self.settings.apply(v, self.info)
        self.assertIs(v.submit.call_args.kwargs["reboot"], False)
        self.assertEqual(v.submit.call_args.kwargs["temp"], 65)
        v.temp.get.return_value = "bad"
        self.settings.apply(v, self.info)
        v.app.dialog.showerror.assert_called_once()
        v.submit.assert_called_once()
