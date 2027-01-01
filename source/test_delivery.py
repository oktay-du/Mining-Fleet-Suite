"""Repeatable local build, installer and packaging contracts."""

import contextlib
import ctypes
import hashlib
import io
import json
import os
import runpy
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import build_linux
import build_notices
import matrix_updater as up
import test_safety
import test_transactions
from test_workflows import Isolated


class Package(Isolated):
    def setUp(self):
        super().setUp()
        self.enterContext(contextlib.chdir(self.home))
        self.pyinstaller = MagicMock()
        self.spec = MagicMock()
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "PyInstaller.__main__": self.pyinstaller,
                    "PyInstaller.building.makespec": self.spec,
                },
            )
        )
        self.enterContext(patch.dict(os.environ, SYSTEMROOT=str(self.home)))

    def test_desktop_and_updater_specs(self):
        spec = self.home / "sample.spec"
        self.spec.main.return_value = str(spec)
        with (
            patch.object(build_notices, "collect", return_value="test notice"),
            patch.object(build_notices, "verify_runtime") as verify,
            patch.object(up, "inventory", return_value={}),
            patch.object(up, "check_layout") as check,
            patch.object(up, "inspect") as inspect,
        ):
            for invalid in ("bad",):
                with self.assertRaises(ValueError):
                    build_notices.freeze(invalid)
            spec.write_text("unexpected")
            with self.assertRaisesRegex(ValueError, "spec"):
                build_notices.freeze("desktop")
            for mode in ("desktop", "updater"):
                spec.write_text("pyz = PYZ(a.pure)")
                build_notices.freeze(mode)
                self.assertEqual(self.spec.main.call_args.kwargs["onefile"], mode == "updater")
                expected = (
                    f"MiningFleet-{up.VERSION}-x64" if mode == "updater" else "MiningFleet"
                )
                self.assertEqual(self.spec.main.call_args.kwargs["name"], expected)
                self.assertIn("Unreviewed binary origin", spec.read_text())
            self.assertEqual(
                (self.home / "build/RUNTIME-NOTICES.txt").read_text(), "test notice"
            )
            inspect.assert_called_once()
            self.assertEqual(verify.call_count, 2)
            check.assert_called_once()
            self.assertEqual(self.pyinstaller.run.call_count, 2)
        with patch("sys.argv", ["build", "bad"]), self.assertRaisesRegex(ValueError, "target"):
            runpy.run_module("build_notices", run_name="__main__")

    def test_runtime_pins_and_desktop(self):
        Path("security").mkdir()
        pins = Path("security/runtime.json")
        pins.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            build_notices.verify_runtime()
        base = Path("dist/MiningFleet/_internal")
        base.mkdir(parents=True)
        entries = {}
        for name in ("libcrypto-3.dll", "libssl-3.dll", "zlib1.dll"):
            entries[name] = hashlib.sha256(name.encode()).hexdigest()
            (base / name).write_bytes(name.encode())
        pins.write_text(json.dumps(entries))
        build_notices.verify_runtime()
        (base / "libssl-3.dll").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "libssl"):
            build_notices.verify_runtime()

    def test_nested_runtime_pins(self):
        Path("security").mkdir()
        names = ["libcrypto-3.dll", "libssl-3.dll", "zlib1.dll"]
        Path("security/runtime.json").write_text(
            json.dumps({name: hashlib.sha256(name.encode()).hexdigest() for name in names})
        )
        outer = MagicMock()
        readers = MagicMock()
        readers.CArchiveReader.return_value = outer
        contents = {name: name.encode() for name in names}
        outer.extract.side_effect = contents.__getitem__
        outer.toc = {names[0], names[1]}
        with patch.dict(sys.modules, {"PyInstaller.archive.readers": readers}):
            for target in ("valid", "outer", "inner", "extra"):
                stream = io.BytesIO()
                with zipfile.ZipFile(stream, "w") as archive:
                    for name in names:
                        data = (
                            b"old" if target == "inner" and name == names[1] else name.encode()
                        )
                        archive.writestr("_internal/" + name, data)
                contents["fleet-package.zip"] = stream.getvalue()
                contents[names[0]] = b"old" if target == "outer" else names[0].encode()
                if target == "extra":
                    outer.toc.add(names[2])
                    contents[names[2]] = b"unknown"
                if target == "valid":
                    build_notices.verify_runtime("test.exe")
                else:
                    with self.assertRaisesRegex(ValueError, "Unreviewed"):
                        build_notices.verify_runtime("test.exe")

    def test_linux_build(self):
        root = self.home / "lib"
        license_path = root / "python3.13/LICENSE.txt"
        license_path.parent.mkdir(parents=True)
        license_path.write_text("python")
        dest = self.home / "out"
        exe = dest / "MiningFleet"

        def fake(args):
            self.assertEqual(args[args.index("--distpath") + 1], str(dest))
            self.assertIn("--noupx", args)
            exe.mkdir(parents=True)

        self.pyinstaller.run.side_effect = fake

        class File:
            def __str__(self):
                return "dist/licenses/COPYING.txt"

            def locate(self):
                return license_path

        with (
            patch.object(
                build_linux, "sys", base_prefix=str(self.home), version_info=(3, 13, 18)
            ),
            patch.object(build_linux.platform, "machine", return_value="x86_64"),
            patch.object(build_linux.platform, "system", return_value="Linux"),
            patch.object(build_linux, "version", return_value="6.22.3"),
            patch.object(
                build_linux, "distribution", return_value=SimpleNamespace(files=[File()])
            ),
            patch.object(build_linux, "verify_runtime") as verify,
        ):
            build_linux.build(dest)
            self.assertEqual(
                [a.args[0] for a in verify.call_args_list], [root, exe / "_internal"]
            )
            self.assertEqual(len(list((exe / "Notices").iterdir())), 2)
            with self.assertRaises(FileExistsError):
                build_linux.build(dest)
        with (
            patch("sys.argv", ["build", str(dest)]),
            patch("platform.machine", return_value="unsupported"),
            self.assertRaises(RuntimeError),
        ):
            runpy.run_module("build_linux", run_name="__main__")

    def test_reviewed_runtime(self):
        package = (
            Path(build_linux.__file__).resolve().parents[1]
            / "Linux/Portable/MiningFleet/_internal"
        )
        if not package.is_dir():
            self.skipTest("Full private archive required")
        build_linux.verify_runtime(package)

    def test_shortcuts_only_after_consent(self):
        import subprocess

        root = self.home / up.NAME
        ps = self.home / "WindowsPowerShell/v1.0/powershell.exe"

        def locate(buf, _size):
            buf.value = str(self.home)
            return len(buf.value)

        with (
            patch.object(up, "os", SimpleNamespace(name="nt")),
            patch.object(ctypes, "windll", create=True) as api,
            patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True),
            patch.object(subprocess, "run") as launch,
            patch.object(up, "shortcut_env", return_value={}),
        ):
            api.kernel32.GetSystemDirectoryW.side_effect = locate
            with (
                patch("builtins.input", return_value="y"),
                self.assertRaisesRegex(ValueError, "PowerShell"),
            ):
                up.shortcuts(root)
            ps.parent.mkdir(parents=True)
            ps.touch()
            with patch("builtins.input", side_effect=["n", "y"]):
                up.shortcuts(root)
            launch.assert_called_once()
            self.assertEqual(
                launch.call_args.args[0][:3], [str(ps), "-NoProfile", "-NonInteractive"]
            )
        with patch.object(up, "os", SimpleNamespace(name="posix")):
            up.shortcuts(root)

    def test_menu_cancellation_and_change(self):
        import tkinter as tk
        from tkinter import filedialog

        with (
            patch.object(tk, "Tk") as window,
            patch.object(filedialog, "askdirectory", side_effect=["", str(self.home)]),
            patch("builtins.input", side_effect=["3", "3", "other", "1", "0"]),
            patch.object(up, "change", return_value=False) as change,
        ):
            up.menu(self.home / "else")
            self.assertEqual(window.return_value.destroy.call_count, 2)
            change.assert_called_once_with(self.home / up.NAME, False)
        with (
            patch("sys.argv", ["up", "--self-test"]),
            patch.object(Path, "open", side_effect=OSError("locked")),
            self.assertRaises(SystemExit),
        ):
            runpy.run_module("matrix_updater", run_name="__main__")
        with (
            patch("sys.stdout", io.TextIOWrapper(io.BytesIO())),
            patch("sys.argv", ["up", "--version"]),
        ):
            up.main()
        with (
            patch.object(
                os, "walk", side_effect=lambda *args, **kw: kw["onerror"](OSError("blocked"))
            ),
            self.assertRaisesRegex(ValueError, "blocked"),
        ):
            up.inventory(self.home)

    def test_rename_faults(self):
        original = Path.rename
        for count, fail_restore in [(0, False), (2, False), (2, True)]:
            with self.subTest(prior=count, locked=fail_restore):
                case = test_safety.Offline()
                case.setUp()
                try:
                    for n in range(count):
                        case.install(n)
                    previous = up.previous(case.root)

                    def rename(src, dst):
                        if dst == case.root and (src != previous or fail_restore):
                            raise OSError("rename failed")
                        return original(src, dst)

                    with (
                        patch.object(Path, "rename", rename),
                        self.assertRaisesRegex(OSError, "rename failed"),
                    ):
                        case.install(3)
                    if fail_restore:
                        self.assertTrue((previous / up.EXE).is_file())
                        self.assertTrue(list(case.home.rglob("saved/" + up.EXE)))
                    elif count:
                        self.assertEqual(
                            (case.root / up.EXE).read_bytes(), test_safety.fixture(revision=1)
                        )
                        self.assertEqual(
                            (previous / up.EXE).read_bytes(), test_safety.fixture(revision=0)
                        )
                    else:
                        self.assertFalse(case.root.exists())
                finally:
                    case.doCleanups()

    def test_empty_disk_and_fresh_rollback(self):
        case = test_transactions.ReleaseWorkflow()
        case.setUp()
        try:
            import fleet

            with (
                patch("shutil.disk_usage", return_value=SimpleNamespace(free=0)),
                self.assertRaisesRegex(OSError, "space"),
            ):
                fleet.action("update")
            case.exe.unlink()
            case.record.unlink()
            original = Path.replace

            def fail(src, dst):
                if dst == case.manifest:
                    raise PermissionError("blocked")
                return original(src, dst)

            with patch.object(Path, "replace", fail), self.assertRaises(PermissionError):
                fleet.action("update")
            self.assertFalse(case.exe.exists())
            self.assertFalse(case.record.exists())
        finally:
            case.doCleanups()
