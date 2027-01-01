"""Dashboard routing, confirmations and event delivery without external operations."""

import ctypes
import os
import queue
import runpy
import sys
import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

import dashboard as ui
import desktop
import devices
import fleet
from dashboard import LOCAL, App
from test_workflows import Isolated, mapping


class Desktop(Isolated):
    def test_entry_modes(self):
        def start(system, *args):
            with (
                patch.object(sys, "platform", system),
                patch.object(sys, "argv", ["desktop", *args]),
            ):
                runpy.run_module("desktop", run_name="__main__")

        with (
            patch.object(sys, "frozen", True, create=True),
            patch.dict(os.environ),
            patch.object(ui, "show") as show,
            patch.object(fleet, "main") as cli,
            patch.object(ctypes, "windll", create=True) as win,
        ):
            kernel = win.kernel32
            kernel.GetConsoleProcessList.side_effect = [1, 2]
            start("win32")
            start("win32")
            kernel.FreeConsole.assert_called_once()
            start("linux", "version")
            cli.assert_called_once()
            with (
                patch.object(os.path, "isdir", return_value=False),
                self.assertRaisesRegex(SystemExit, "TrueType"),
            ):
                start("linux")
            with patch.object(os.path, "isdir", return_value=True):
                start("linux")
                self.assertEqual(show.call_count, 3)
                with (
                    patch.object(tk, "Tk", side_effect=RuntimeError("probe")),
                    self.assertRaisesRegex(RuntimeError, "probe"),
                ):
                    start("linux", "--check-ui")
        with (
            patch.object(tk, "Tk", side_effect=RuntimeError("dashboard")),
            self.assertRaisesRegex(RuntimeError, "dashboard"),
        ):
            runpy.run_module("dashboard", run_name="__main__")
        with patch.object(tk, "Tk") as root, patch.object(ui, "App") as app:
            ui.show()
            app.assert_called_once_with(root.return_value)
            root.return_value.mainloop.assert_called_once()

    def test_forbidden_check(self):
        with (
            patch.object(tk, "Tk") as root,
            patch.object(
                desktop, "inspect_widgets", side_effect=lambda *_: fleet.action("status")
            ),
            patch.object(ui.App, "__init__", return_value=None),
            self.assertRaisesRegex(AssertionError, "Unexpected operation"),
        ):
            desktop.check_ui()
        root.return_value.destroy.assert_called_once()
        self.assertEqual(fleet.HOME, self.home)

    @unittest.skipUnless(
        os.environ.get("DISPLAY") and sys.platform == "linux", "Tk display required"
    )
    def test_empty_dashboard(self):
        root = tk.Tk()
        root.withdraw()

        def cleanup():
            for job in root.tk.splitlist(root.tk.call("after", "info")):
                root.after_cancel(job)
            root.destroy()

        self.addCleanup(cleanup)
        fleet.save("cluster.json", dict(id="sample"))
        with (
            patch.object(App, "tick"),
            patch.object(App, "async_call"),
            patch.object(devices, "nearby", return_value=[]),
            patch.object(fleet, "group_status", return_value={}),
        ):
            app = App(root)
            info = dict(
                host="demo",
                os="Linux",
                kernel="test",
                arch="amd64",
                cards=[],
                legacy=False,
                group={},
                managed=[],
                boot="nvidia",
                app=False,
                mining=False,
                config=None,
                wsl=False,
            )
            desktop.inspect_widgets(root, app, info)
            self.assertFalse(app.busy)


class Commands(Isolated):
    def setUp(self):
        super().setUp()
        self.app = MagicMock()
        self.app.busy = set()
        self.app.info = {}
        self.app.q = queue.Queue()
        self.ask = self.app.dialog.askyesno

    def test_close_and_control(self):
        a = self.app
        a.dialog.cancel.side_effect = [True, False, False, False]
        self.ask.return_value = False
        App.close(a)
        App.close(a)
        a.busy.add("sample")
        App.close(a)
        a.write.assert_called_once()
        a.root.destroy.assert_not_called()
        a.busy.clear()
        self.ask.return_value = True
        App.close(a)
        a.root.destroy.assert_called_once()
        with patch.object(fleet, "group_status", return_value=dict(member="a", master="b")):
            self.ask.side_effect = [False, True]
            App.takeover(a)
            App.takeover(a)
            a.dispatch.assert_called_once_with(LOCAL, "takeover")
        a.closed = False
        App.tick(a)
        a.root.after.assert_called_with(8000, a.tick)
        App.register(a)
        a.navigation.open.assert_called_with("settings.ssh")

    def test_queue(self):
        a = self.app
        a.table.get_children.return_value = [LOCAL]
        a.table.exists.return_value = False
        a.selected.return_value = LOCAL
        callback = MagicMock()
        a.closed = False
        a.polls.drain.return_value = ({}, [])
        a.polls.answers.empty.return_value = True
        a.next_age = 0

        def inline(target, daemon):
            thread = MagicMock()
            thread.start.side_effect = target
            return thread

        with patch.object(ui.threading, "Thread", side_effect=inline):
            App.async_call(a, callback, lambda: "ok")
            App.async_call(a, "lab", MagicMock(side_effect=ValueError("offline")))
            App.async_call(a, "work", lambda: 42)
        App.events(a)
        callback.assert_called_once_with("ok", None)
        self.assertIn("offline", a.write.call_args_list[0].args[0])
        a.info = {
            LOCAL: dict(node=dict(online=True, height=2, target=4, peers=3, managed=True))
        }
        App.detail(a)
        self.assertIn("50.0%", a.node_info.configure.call_args.kwargs["text"])

    def test_local_execution(self):
        a = self.app
        a.async_call.side_effect = lambda host, fn: fn()
        with (
            patch.object(fleet, "benchmark") as cpu,
            patch.object(fleet, "gpu_benchmark") as gpu,
            patch.object(fleet, "action") as action,
        ):
            for cmd in ["bench", "gpu-bench", "status"]:
                a.busy.clear()
                App.dispatch(a, LOCAL, cmd, [1])
            cpu.assert_called_once_with([1])
            gpu.assert_called_once_with()
            action.assert_called_once_with("status", [1])

    def test_registration(self):
        a = self.app
        with (
            patch.object(ui, "ttk") as widgets,
            patch.object(devices, "nearby", side_effect=OSError),
            patch.object(
                devices, "target", side_effect=[ValueError("bad"), dict(host="example")]
            ),
            patch.object(devices, "register") as register,
        ):
            App.registration_form(a, MagicMock())
            connect = widgets.Button.call_args.kwargs["command"]
            connect()
            a.dialog.showerror.assert_called_once()
            a.async_call.assert_not_called()
            a.async_call.side_effect = lambda label, fn: fn()
            connect()
            register.assert_called_once_with(dict(host="example"))

    def test_validation_and_save(self):
        a = self.app

        def variable(value):
            field = MagicMock()
            field.get.return_value = value
            return field

        group = dict(role="Master")
        info = dict(config=dict(self.cfg, worker="auto"))
        with (
            patch.object(ui, "ttk") as widgets,
            patch.object(tk, "StringVar", side_effect=variable),
            patch.object(fleet, "group_status", return_value=group) as current,
        ):
            with self.assertRaises(ValueError) as caught:
                App.edit(a, LOCAL, dict(config=dict(self.cfg, unknown=True)), MagicMock())
            self.assertEqual(
                str(caught.exception),
                ui.tr("This profile has unknown fields. Saving is disabled."),
            )
            App.edit(a, "target", info, MagicMock())
            submit = widgets.Button.call_args.kwargs["command"]
            current.return_value = {}
            submit()
            current.return_value = group
            a.profiles.fields["threads"].get.return_value = "bad"
            submit()
            self.assertEqual(a.dialog.showerror.call_count, 2)
            a.profiles.fields["threads"].get.return_value = "1"
            self.ask.side_effect = [False, True]
            submit()
            a.profiles.save_config.assert_not_called()
            with patch.object(
                fleet,
                "validate",
                return_value=dict(fleet.EXAMPLE, opca_address="demo", gpu="srb"),
            ):
                submit()
            self.assertEqual(a.profiles.save_config.call_args.args[-1]["worker"], "auto")
            self.assertIn("GPU", self.ask.call_args.args[1])
            current.return_value = {}
            App.edit(a, LOCAL, dict(config=self.cfg), MagicMock())
            self.ask.side_effect = None
            widgets.Button.call_args.kwargs["command"]()
            self.assertEqual(a.profiles.save_config.call_count, 2)

    def test_driver_prompts(self):
        a = self.app
        fleet.save("devices.json", {"win": {"kind": "Windows"}})
        with patch.object(ui, "ttk") as widgets, patch("webbrowser.open") as browser:
            App.drivers(a, LOCAL)
            buttons = widgets.Button.call_args_list
            self.assertEqual(len(buttons), 4)
            for answer in [False, True]:
                self.ask.return_value = answer
                for call in buttons:
                    call.kwargs["command"]()
                self.assertEqual(a.dispatch.call_count, 5 if answer else 1)
            widgets.reset_mock()
            App.drivers(a, "legacy")
            self.assertEqual(widgets.Button.call_count, 3)
            widgets.reset_mock()
            App.drivers(a, "win")
            for call in widgets.Button.call_args_list[1:]:
                call.kwargs["command"]()
            self.assertEqual(browser.call_count, 3)

    def test_target_constraints(self):
        a = self.app
        fleet.save(
            "devices.json", {"old": dict(kind="Legacy Linux"), "test": dict(kind="Linux")}
        )
        self.ask.return_value = False
        a.selected.return_value = None
        App.command(a, "stop")
        a.selected.return_value = "old"
        for cmd in ["disable", "opca-pool", "config"]:
            App.command(a, cmd)
        a.info["old"] = dict(group=dict(revision=1))
        for cmd in ["opca-pool", "check"]:
            App.command(a, cmd)
        a.selected.return_value = "test"
        for cmd in ["node-add", "drivers", "config", "bench"]:
            App.command(a, cmd)
        a.settings.select.assert_called_once_with("test")
        a.profiles.select.assert_called_once_with("test")
        a.dispatch.assert_not_called()
        self.ask.return_value = True
        App.command(a, "remove")
        self.assertEqual(list(mapping(fleet.read("devices.json"))), ["old"])
        a.table.selection_set.assert_called_with(LOCAL)

    def test_local_prompts(self):
        a = self.app
        a.selected.return_value = LOCAL
        self.ask.return_value = True
        with patch.object(ui.filedialog, "askopenfilename", side_effect=["", "file"]):
            App.command(a, "node-add")
            a.dispatch.assert_not_called()
            App.command(a, "node-add")
            a.dispatch.assert_called_once_with(LOCAL, "node-add", "file")
        a.dialog.askstring.side_effect = [None, "bad", "2,4"]
        for _ in range(3):
            App.command(a, "bench")
        a.dispatch.assert_called_with(LOCAL, "bench", [2, 4])
        with patch.object(
            fleet, "selected", side_effect=[ValueError("profile"), dict(self.cfg, gpu="srb")]
        ):
            App.command(a, "start")
            self.assertEqual(a.dispatch.call_count, 2)
            App.command(a, "gpu-bench")
            self.assertIn("GPU", self.ask.call_args.args[1])
            a.dispatch.assert_called_with(LOCAL, "gpu-bench")
