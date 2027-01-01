"""PyInstaller entry point for both the dashboard and its background worker."""

import os
import sys

import fleet


def verify_ui(condition, step):
    if not condition:
        raise RuntimeError(f"UI verification failed at {step}.")


def check_ui(language="en", scaling=1.333, *, large=False, reduced=False):
    """Exercise only synthetic widgets. No inventory, startup task, polling or service."""
    import tempfile
    import tkinter as tk
    from contextlib import contextmanager
    from pathlib import Path

    @contextmanager
    def substitute(target, key, value):
        previous = getattr(target, key)
        setattr(target, key, value)
        try:
            yield
        finally:
            setattr(target, key, previous)

    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected operation during UI test")

    with tempfile.TemporaryDirectory() as temp, substitute(fleet, "HOME", Path(temp)):
        fleet.save(
            "desktop-ui.json", dict(language=language, large=large, reduce=reduced, matrix=True)
        )
        import dashboard
        import devices
        import optimizer

        info = dict(
            host="demo",
            os="Windows",
            kernel="test",
            arch="amd64",
            wsl=False,
            cards=[
                optimizer.card(
                    "0000:01:00.0", "10de", "28a0", "0000:0000", "Synthetic GPU", "demo"
                )
            ],
            app=False,
            mining=False,
            legacy=False,
            group={},
            managed=[],
            boot="nvidia",
            source=False,
            pascal_ready=False,
            config=dict(fleet.EXAMPLE, account="example", worker="demo", threads=1),
        )
        root = tk.Tk()
        root.withdraw()
        failures = []
        root.report_callback_exception = lambda *args: failures.append(args[0].__name__)
        try:
            root.tk.call("tk", "scaling", scaling)
            with (
                substitute(dashboard.App, "tick", lambda self: None),
                substitute(dashboard.App, "async_call", forbidden),
                substitute(dashboard.App, "request_settings", forbidden),
                substitute(devices, "nearby", lambda: []),
                substitute(optimizer, "inventory", forbidden),
                substitute(fleet, "action", forbidden),
            ):
                app = dashboard.App(root)
                inspect_widgets(root, app, info)
                verify_ui(not failures, "callbacks")
        finally:
            root.destroy()


def inspect_widgets(root, app, info):
    import tkinter as tk
    from types import SimpleNamespace

    import dashboard
    import devices
    import gpu_panel

    app.settings.data = info
    app.settings.draw(info)
    if info["config"]:
        app.edit(dashboard.LOCAL, info, app.profiles.body)
        verify_ui(set(app.profiles.fields) == set(fleet.EXAMPLE), "profile fields")
        verify_ui(not app.profiles.dirty(), "unchanged profile")
        app.profiles.fields["worker"].set("draft-test")
        verify_ui(app.profiles.dirty(), "edited profile")
    app.profiles.generation += 1
    app.settings.generation += 1
    app.navigation.open("settings.devices")
    if info["cards"]:
        view = gpu_panel.Optimizer(app.settings, dashboard.LOCAL, info, info["cards"][0])
        gpu_panel.BiosView(view, info["cards"][0])
        app.navigation.prev()
        verify_ui(app.navigation.stack[-1] == "optimize", "optimizer navigation")
        app.navigation.prev()
        verify_ui(app.navigation.stack[-1] == "settings.devices", "device navigation")
    app.drivers(dashboard.LOCAL)
    app.navigation.prev()
    verify_ui(app.navigation.stack[-1] == "settings.devices", "return from drivers")
    root.after(10, app.dialog.cancel)
    verify_ui(not app.dialog.askyesno("Test", "Cancel"), "cancel")
    verify_ui(
        not any(isinstance(child, tk.Toplevel) for child in root.winfo_children()),
        "dialog lifetime",
    )
    for route in app.navigation.keys:
        app.navigation.open(route)
        root.update_idletasks()
        app.navigation.changed()
        verify_ui(app.navigation.stack[-1] == route, "navigation")
        if route == "settings.interfaces":
            import runtime314

            status = runtime314.shared_setup()
            expected = (
                f"SharedSetup v3 · base · {status['approval']} · verified={status['verified']}"
            )
            verify_ui(
                app.navigation.shared_status.cget("text") == expected, "SharedSetup v3 label"
            )
    if info["config"]:
        verify_ui(app.profiles.fields["worker"].get() == "draft-test", "draft retention")
    verify_ui(
        all((fleet.ROOT / file).is_file() for file in devices.PACKAGE), "package contents"
    )
    nav = app.navigation
    nav.resize(SimpleNamespace(width=920, height=600))
    verify_ui(nav.small and nav.compact.winfo_manager() == "pack", "small window")
    nav.resize(SimpleNamespace(width=2200, height=2000))
    verify_ui(not nav.small and nav.side.winfo_manager() == "pack", "large window")
    import i18n

    verify_ui(
        str(nav.side.pack_info()["side"]) == ("right" if i18n.LANGUAGE == "ar" else "left"),
        "navigation direction",
    )
    for key in ("<Escape>", "<Alt-Left>", "<F1>"):
        verify_ui(root.bind(key), "key binding")
    nav.open("overview")
    nav.open("help")
    nav.prev()
    verify_ui(nav.stack[-1] == "overview", "keyboard back")
    verify_ui(not app.busy, "idle window")
    import status_board

    app.hosts = [dashboard.LOCAL] + [f"demo{i}" for i in range(status_board.PAGE)]
    app.info = {h: {} for h in app.hosts}
    app.accept(
        {
            dashboard.LOCAL: dict(pause="off", autostart=False, host="demo"),
            "demo0": {"error": "offline"},
        }
    )
    app.render()
    verify_ui("old" in app.table.item("demo0", "tags"), "offline status")
    app.turn(1)
    verify_ui(len(app.table.get_children()) == 1, "paged table")
    app.turn(-1)
    verify_ui(app.table.exists(dashboard.LOCAL), "first page")


def main():
    if sys.argv[1:] == ["--runtime-info"]:
        from runtime314 import report

        report(desktop=True)
        return
    if (
        sys.platform == "linux"
        and getattr(sys, "frozen", False)
        and (len(sys.argv) == 1 or sys.argv[1] in ("--check-ui", "gui"))
    ):
        # This Tk distribution needs a compatible, local TrueType font cache.
        if not any(
            os.path.isdir(path)
            for path in ("/usr/share/fonts/truetype", "/usr/share/fonts/TTF")
        ):
            sys.exit("Install system TrueType fonts (e.g. fonts-dejavu-core) for the desktop.")
        os.environ["FONTCONFIG_FILE"] = str(fleet.ROOT / "fonts.conf")
    if sys.argv[1:] == ["--check-ui"]:
        check_ui()
    elif len(sys.argv) == 1:
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            import ctypes

            ids = (ctypes.c_uint32 * 2)()
            if ctypes.windll.kernel32.GetConsoleProcessList(ids, 2) == 1:
                ctypes.windll.kernel32.FreeConsole()
        import dashboard

        dashboard.show()
    else:
        fleet.main()


if __name__ == "__main__":
    main()
