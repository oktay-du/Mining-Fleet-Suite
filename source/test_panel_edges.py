"""Synthetic settings forms, navigation, scrolling and inline dialog interactions."""

import os
import sys
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import gpu_panel as panel
import optimizer as opt
import suite_ui as ui
from gpu_panel import Settings
from suite_ui import Navigation
from test_workflows import Isolated


class ControlState(Isolated):
    def test_tooltip(self):
        widget = MagicMock()
        root = widget.winfo_toplevel.return_value
        root.winfo_rootx.return_value = root.winfo_rooty.return_value = 0
        root.winfo_width.return_value = 200
        widget.winfo_rooty.return_value = 70
        widget.winfo_height.return_value = 10
        panel.tip(widget, "test")
        show, close = [call.args[1] for call in widget.bind.call_args_list[:2]]
        with patch.object(tk, "Label") as label:
            popup = label.return_value
            popup.winfo_reqwidth.return_value = 100
            popup.winfo_reqheight.return_value = 20
            for height, y in [(90, 47), (300, 84)]:
                root.winfo_height.return_value = height
                show(SimpleNamespace(x_root=199))
                popup.place.assert_called_with(x=94, y=y)
            close()
            close()
            self.assertEqual(popup.destroy.call_count, 2)

    def test_missing_device_and_dirty(self):
        s = MagicMock()
        s.host = "old"
        s.hosts = []
        s.profile = False
        s.data = None
        Settings.targets(s, {})
        self.assertFalse(Settings.dirty(s))
        s.data = {"host": "old"}
        s.original = (False, False, "old", 70)
        s.device_state.return_value = (False, False, "new", 70)
        self.assertTrue(Settings.dirty(s))
        s.app.dialog.askyesno.return_value = False
        Settings.select(s, "new")
        s.app.request_settings.assert_not_called()
        child = MagicMock()
        s.body.winfo_children.return_value = [child]
        s.generation = 5
        Settings.select(s, "new", after_save=True)
        child.destroy.assert_called_once()
        self.assertEqual(s.host, "new")
        s.combo.current.assert_not_called()

    def test_reload_only_current_snapshot(self):
        s = MagicMock()
        s.profile = True
        s.app.busy = set()
        s.host = "device"
        info = s.data = {"original": True}
        s.app.settings.host = s.host
        s.app.settings.dirty.return_value = False
        Settings.save_config(s, s.host, info, self.cfg)
        s.submit.assert_called_once_with(s.host, info, "configure", config=self.cfg)
        for change in [True, False]:
            Settings.submit(s, s.host, info, "configure")
            if change:
                s.data = {}
            s.app.async_call.call_args.args[0]("ok", None)
            if change:
                s.select.assert_not_called()
                s.data = info
        self.assertEqual(s.app.settings.generation, 0)
        self.assertTrue(s.select.call_args.kwargs["after_save"])

    def test_no_restart(self):
        s = MagicMock()
        s.boot.get.return_value = "nvidia"
        info = dict(boot="nvidia", managed=[])
        s.app.dialog.askyesno.side_effect = [False, True]
        Settings.apply(s, info)
        s.submit.assert_not_called()
        Settings.apply(s, info)
        self.assertFalse(s.submit.call_args.kwargs["reboot"])

    def test_navigation_guard(self):
        nav = MagicMock()
        nav.cfg = dict(large=False)
        nav.small = True
        Navigation.resize(nav, SimpleNamespace(width=100, height=100))
        nav.side.pack_forget.assert_not_called()
        Navigation.open(nav, "jobs")
        nav.book.select.assert_not_called()
        nav.stack = ["jobs"]
        nav.app.dialog.cancel.return_value = False
        self.assertEqual(Navigation.prev(nav), "break")
        nav.open.assert_not_called()
        nav.app.dialog.active = None
        nav.details = {}
        nav.pages = {"settings.devices": MagicMock(generation=0, host="local")}
        Navigation.open(nav, "settings.devices")
        nav.pages["settings.devices"].select.assert_called_once_with("local")

    def test_viewport(self):
        p = MagicMock()
        v, h = MagicMock(), MagicMock()
        v.winfo_reqwidth.return_value = h.winfo_reqheight.return_value = 10
        with (
            patch.object(tk, "Canvas") as canvas,
            patch.object(ttk, "Frame") as frame,
            patch.object(ttk, "Scrollbar", side_effect=[v, h]) as bars,
        ):
            body = frame.return_value
            self.assertIs(ui.viewport(p), body)
            self.assertEqual(bars.call_count, 2)
            resize = p.bind.call_args.args[1]
            p.winfo_width.return_value = 1
            p.winfo_height.return_value = 100
            resize()
            c = canvas.return_value
            c.itemconfigure.assert_not_called()
            p.winfo_width.return_value = 200
            body.winfo_reqwidth.return_value = 150
            body.winfo_reqheight.return_value = 80
            resize()
            self.assertEqual(c.itemconfigure.call_args.kwargs["width"], 200)
            body.winfo_reqwidth.return_value = 220
            body.winfo_reqheight.return_value = 120
            resize()
            self.assertEqual(c.itemconfigure.call_args.kwargs["height"], 120)
            scroll = p.winfo_toplevel.return_value.bind.call_args.args[1]
            for widget, delta in [
                ("outside", 0),
                (str(body) + ".child", 120),
                (str(body) + ".child", -120),
            ]:
                scroll(SimpleNamespace(widget=widget, delta=delta, num=5))
            self.assertEqual([c.args[0] for c in c.yview_scroll.call_args_list], [-1, 1])

    def test_preferences(self):
        nav = MagicMock()
        nav.cfg = dict(large=False)
        with (
            patch.object(tk, "BooleanVar") as flag,
            patch.object(ui, "ttk") as widgets,
            patch.object(ui.link, "save_pref") as save,
        ):
            Navigation.toggle(nav, None, "large", "larger")
            toggle = widgets.Checkbutton.call_args.kwargs["command"]
            save.return_value = dict(large=True)
            toggle()
            flag.return_value.get.return_value = False
            save.side_effect = OSError("read only")
            toggle()
            flag.return_value.set.assert_called_with(True)
            widgets.Combobox.side_effect = [MagicMock(), MagicMock()]
            Navigation.build(nav, "settings.general", None)
            for combo in (nav.start_combo, nav.language_combo):
                combo.current.return_value = 0
                change = combo.bind.call_args.args[1]
                change(None)
                save.side_effect = None
                change(None)
                save.side_effect = OSError("read only")
            self.assertEqual(nav.app.dialog.showerror.call_count, 3)


@unittest.skipUnless(
    os.environ.get("DISPLAY") and sys.platform == "linux", "Tk display required"
)
class Forms(Isolated):
    def setUp(self):
        super().setUp()
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_inline(self):
        dialog = ui.InlineDialog(self.root)
        dialog.active = MagicMock()
        self.assertIsNone(dialog.showinfo("active", "text"))
        dialog.active = None

        def answer(value):
            if dialog.active is not None:
                dialog.active.set(value)

        before = MagicMock()
        with patch.object(self.root, "focus_get", return_value=before):
            self.root.after(10, answer, "yes")
            self.assertEqual(dialog.askstring("threads", "counts", "2,4"), "2,4")
            before.focus_set.assert_called_once()
            self.root.after(10, answer, "no")
            self.assertIs(dialog.askyesnocancel("restart", "confirm"), False)
            self.assertIsNone(dialog.active)

    def test_actions(self):
        nav = MagicMock()
        output = ui.box(self.root)
        nav.ai_output = output
        nav.ai_input.get.return_value = "example"
        operation = MagicMock(return_value=dict(ok=True))
        Navigation.actions(nav, self.root, output, [("check", operation)])
        row = self.root.winfo_children()[-1]
        ttk.Label(row, text="status").pack()
        button = row.winfo_children()[0]
        if not isinstance(button, ttk.Button):
            self.fail("Expected action button")
        button.invoke()
        self.assertTrue(button.instate(["disabled"]))
        done, work = nav.app.async_call.call_args.args
        done(work(), None)
        operation.assert_called_once_with("example")
        self.assertIn("true", output.get("1.0", "end"))
        self.assertTrue(button.instate(["!disabled"]))

    def test_gpu_and_bios(self):
        app = MagicMock()
        app.navigation.detail.side_effect = lambda *a, **k: ttk.Frame(self.root)
        p = Settings(self.root, app)
        gpu = opt.card("a", "10de", "1b06", "1043:85e4", "GTX 1080 Ti", "nvidia")
        amd = opt.card("b", "1002", "67df", "1462:341b", "RX 570", "test")
        info = dict(
            os="Linux",
            kernel="test",
            arch="amd64",
            wsl=False,
            legacy=True,
            host="lab",
            app=False,
            mining=False,
            boot="nvidia",
            temp=70,
            cards=[gpu, amd],
            managed=["a"],
            pascal_ready=False,
            source=True,
        )
        self.enterContext(patch.object(p, "data", info))
        p.draw(info)
        self.assertEqual(p.temp.get(), "70")
        view = panel.Optimizer(p, "lab", info, gpu)
        view.show_all.set(True)
        view.render()
        view.set_keys(["curve"])
        view.values["rs"].set(True)
        view.toggle("rs")
        self.assertEqual(view.selected_keys, ["rs"])
        with (
            patch.object(view, "clipboard_clear"),
            patch.object(view, "clipboard_append") as copy,
        ):
            view.copy()
            self.assertIn(opt.INDEX["rs"]["url"], copy.call_args.args[0])
        with patch.object(p, "submit") as submit:
            app.dialog.askyesno.side_effect = [False, True]
            view.apply()
            submit.assert_not_called()
            view.values["rs"].set(False)
            view.toggle("rs")
            view.apply()
            info["os"] = "Windows"
            view.set_keys(["curve"])
            view.apply()
            self.assertEqual(submit.call_args.kwargs["keys"], ["curve"])
            app.navigation.prev.assert_called_once()
        bios = panel.BiosView(p, amd)
        with (
            patch.object(bios, "clipboard_clear"),
            patch.object(bios, "clipboard_append") as copy,
        ):
            bios.copy()
            self.assertIn("1002:67df:1462:341b", copy.call_args.args[0])
        data = dict(size=50, ids=[], sub="", boards=[], labels=[], memory=[], sha256="abc")
        with (
            patch.object(panel.filedialog, "askopenfilename", side_effect=["", "bad", "good"]),
            patch.object(
                panel.vbios, "inspect_rom", side_effect=[ValueError("ROM error"), data]
            ),
            patch.object(panel.vbios, "compare", return_value="sample"),
        ):
            old = bios.result.get()
            bios.choose()
            self.assertEqual(bios.result.get(), old)
            bios.choose()
            self.assertIn("ROM error", bios.result.get())
            bios.choose()
            self.assertIn("SHA-256   abc", bios.result.get())

    def test_detail_replacement(self):
        nav = MagicMock()
        nav.book = ttk.Notebook(self.root)
        nav.stack = ["overview", "test"]
        old = MagicMock()
        nav.details = {"test": (old, "first", "overview")}
        Navigation.detail(nav, "test", "second")
        old.destroy.assert_called_once()
        self.assertEqual(nav.details["test"][1], "second")
