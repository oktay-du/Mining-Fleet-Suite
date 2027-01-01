"""Offline regression checks for the build contract and diagnostic path."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import check_build314 as build
import desktop
import fleet
import matrix_updater
import runtime314


class RuntimeTests(unittest.TestCase):
    def test_inventory(self):
        exe = Path("fixture/python.exe")
        expected = {"package": "1"}
        record = {"executable": str(exe), "packages": expected}
        catalog = {"environments": [record]}
        self.assertEqual(build.check(expected, expected, catalog, exe), "matched")
        self.assertEqual(build.check(expected, expected, None, exe), "isolated")
        for packages in ({}, {"package": "2"}, {**expected, "extra": "1"}):
            with self.assertRaisesRegex(ValueError, "drift"):
                build.check(packages, expected, catalog, exe)
        for invalid in ({}, {"environments": [record, record]}):
            with self.assertRaisesRegex(ValueError, "shared"):
                build.check(expected, expected, invalid, exe)

    def test_target(self):
        good = dict(
            version="3.14.11",
            bits=64,
            implementation="cpython",
            gil=True,
            jitAvailable=True,
            jitEnabled=True,
        )
        with (
            patch("sysconfig.get_platform", return_value="win-amd64"),
            patch("sysconfig.get_config_var", return_value=0),
            patch.object(runtime314, "state", return_value=good) as state,
        ):
            self.assertEqual(runtime314.require_target(), good)
            for key in good:
                state.return_value = {**good, key: False}
                with self.assertRaises(ValueError):
                    runtime314.require_target()
            state.return_value = dict(good, jitAvailable=False, jitEnabled=False)
            self.assertFalse(runtime314.require_target(strict_jit=False)["jitEnabled"])
            state.return_value = good
            with (
                patch("sysconfig.get_config_var", return_value=1),
                self.assertRaises(ValueError),
            ):
                runtime314.require_target()

    def test_worker(self):
        with (
            patch.object(fleet, "WIN", True),
            patch.object(fleet.releases, "clean_environment", return_value={}),
            patch.dict(os.environ, {"MINING_FLEET_JIT": "1"}),
        ):
            self.assertEqual(fleet.worker_environment(), {"PYTHON_JIT": "1"})
            os.environ["MINING_FLEET_JIT"] = "0"
            self.assertEqual(fleet.worker_environment()["PYTHON_JIT"], "0")

    def test_runtime_does_not_read_profile(self):
        for main in (desktop.main, matrix_updater.main):
            with (
                patch.object(fleet, "read", side_effect=AssertionError),
                patch.object(sys, "argv", ["fixture", "--runtime-info"]),
                contextlib.redirect_stdout(io.StringIO()) as buf,
            ):
                main()
                result = json.loads(buf.getvalue())
                self.assertEqual(result["version"], sys.version.split()[0])
                self.assertNotIn("torch", result["modules"])

    def test_legacy_layout_is_read_only(self):
        with (
            patch.object(matrix_updater, "layout_hash", return_value=matrix_updater.LEGACY_313),
            self.assertRaisesRegex(ValueError, "Unreviewed"),
        ):
            matrix_updater.check_layout([])

    def test_current_portable_needs_exact_bytes(self):
        import tempfile

        from test_safety import fixture

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Windows"
            root.mkdir()
            exe = root / matrix_updater.EXE
            exe.write_bytes(fixture())
            package = Path(tmp) / "package.zip"
            with (
                patch.object(matrix_updater, "DATA", package),
                patch.object(matrix_updater, "LAYOUT", matrix_updater.layout_hash([exe.name])),
            ):
                matrix_updater.pack(root, package)
                self.assertEqual(matrix_updater.installed(root), matrix_updater.VERSION)
                exe.write_bytes(fixture(revision=1))
                with self.assertRaisesRegex(ValueError, "Modified portable"):
                    matrix_updater.installed(root)

    def test_catalog_cli_and_duplicate_names(self):
        import runpy
        import tempfile
        from types import SimpleNamespace

        versions = dict(
            line.split()[0].split("==")
            for line in Path(build.__file__)
            .with_name("requirements-win314.lock")
            .read_text()
            .splitlines()
        )
        records = [
            SimpleNamespace(metadata={"Name": k}, version=v, locate_file=lambda _: sys.prefix)
            for k, v in versions.items()
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, LOCALAPPDATA=tmp),
            patch.object(build.metadata, "distributions", return_value=records),
            patch.object(runtime314, "require_target", return_value={}),
            patch.object(sys, "argv", ["check_build314", "--shared"]),
            contextlib.redirect_stdout(io.StringIO()) as buf,
        ):
            with self.assertRaisesRegex(ValueError, "inventory missing"):
                runpy.run_module("check_build314", run_name="__main__")
            inventory = Path(tmp) / "App-Verbund/SharedSetup/inventory.json"
            inventory.parent.mkdir(parents=True)
            inventory.write_text(
                json.dumps(
                    {"environments": [dict(executable=sys.executable, packages=versions)]}
                )
            )
            with (
                patch.object(sys, "base_prefix", sys.prefix),
                self.assertRaisesRegex(ValueError, "isolated"),
            ):
                runpy.run_module("check_build314", run_name="__main__")
            with (
                patch.object(sys, "prefix", tmp),
                patch.object(
                    sys, "flags", SimpleNamespace(no_user_site=1, optimize=0, verbose=0)
                ),
            ):
                runpy.run_module("check_build314", run_name="__main__")
            self.assertEqual(json.loads(buf.getvalue())["inventory"], "matched")
            records.append(records[0])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                build.packages()

    def test_entrypoints(self):
        import runpy

        with (
            patch.object(runtime314, "require_target", return_value={}),
            patch.object(fleet, "main") as cli,
            patch.object(sys, "path", list(sys.path)),
            patch.object(sys, "argv", ["start314", "--cli", "commands"]),
        ):
            runpy.run_module("start314", run_name="import_probe")
            cli.assert_not_called()
            runpy.run_module("start314", run_name="__main__")
            cli.assert_called_once()
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            runpy.run_module("runtime314", run_name="__main__")
            self.assertIn("jitEnabled", json.loads(buf.getvalue()))
        with (
            patch.object(runtime314, "require_target", side_effect=ValueError("wrong build")),
            patch.object(sys, "argv", ["build_notices", "desktop"]),
            self.assertRaisesRegex(ValueError, "wrong build"),
        ):
            runpy.run_module("build_notices", run_name="__main__")

    def test_dll_origin_and_errors(self):
        import ctypes
        import tempfile
        from unittest.mock import MagicMock

        with patch.object(sys, "platform", "linux"), self.assertRaises(OSError):
            runtime314.desktop_libraries()
        kernel = MagicMock()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(runtime314, "__file__", str(Path(tmp) / "runtime314.py")),
            patch.object(sys, "platform", "win32"),
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "dllhandle", 117, create=True),
            patch.object(ctypes, "WinDLL", create=True, return_value=kernel),
            patch("tkinter.Tcl") as tcl,
        ):
            kernel.GetModuleFileNameW.return_value = 0
            kernel.GetModuleHandleW.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "Missing DLL"):
                runtime314.desktop_libraries()
            kernel.GetModuleHandleW.return_value = 42
            kernel.GetModuleFileNameW.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "Missing DLL"):
                runtime314.desktop_libraries()
            origin = Path(__file__).resolve()

            def location(handle, buf, size):
                buf.value = str(origin)
                return len(buf.value)

            kernel.GetModuleFileNameW.side_effect = location
            with self.assertRaisesRegex(RuntimeError, "Unexpected origin"):
                runtime314.desktop_libraries()
            origin = Path(tmp) / "fixture.dll"
            origin.write_bytes(b"synthetic")
            tcl.return_value.eval.return_value = "9.0.5"
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                runtime314.report(desktop=True)
                data = json.loads(buf.getvalue())
                self.assertEqual(len(data["loaded"]), 7)
                self.assertEqual(data["pythonDllPath"], str(origin.resolve()))
                self.assertEqual(
                    kernel.GetModuleFileNameW.call_args_list[-7].args[0].value, 117
                )
