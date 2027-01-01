"""Offline failure tests. No process, hardware, real account or pool required."""

import contextlib
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import fleet
import matrix_updater as up
import suite_link as link


def fixture(machine=0x8664, revision=0):
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    struct.pack_into("<4sH", data, 128, b"PE\0\0", machine)
    struct.pack_into("<H", data, 152, 0x20B)
    data[-1] = revision
    return bytes(data)


class Offline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "Test ü space"
        self.root = self.home / up.NAME
        self.package = Path(temp.name) / "test.zip"
        stack = self.enterContext(contextlib.ExitStack())
        stack.enter_context(patch.object(up, "LAYOUT", up.layout_hash([up.EXE])))
        stack.enter_context(patch.object(fleet, "HOME", self.home / "profile"))
        stack.enter_context(patch("subprocess.Popen", side_effect=AssertionError))
        stack.enter_context(patch.object(link, "local", side_effect=AssertionError))
        stack.enter_context(patch.object(fleet.socket, "gethostname", return_value="test"))
        stack.enter_context(patch.object(fleet, "boot_identity", return_value="boot2"))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def archive(self, body, extra=None, version=up.VERSION, wrong=False):
        files = {up.EXE: body, **(extra or {})}
        m = {
            "app": up.PRODUCT,
            "version": version,
            "files": {k: up.digest(v) for k, v in files.items()},
        }
        if wrong:
            m["files"][up.EXE] = "0" * 64
        with zipfile.ZipFile(self.package, "w") as z:
            for k, v in files.items():
                z.writestr(k, v)
            z.writestr(up.MARK, json.dumps(m))
        return self.package

    def install(self, version):
        pkg = self.archive(fixture(revision=version), version=up.VERSION)
        return up.change(self.root, False, pkg, lambda _: "UPDATE")

    def test_repeated_update_preserves_last_distinct_rollback(self):
        fleet.save("config.json", {"signal": "ü", "extension": {"future": 1}})
        fleet.save("control.json", {"pause": "manual"})
        (fleet.HOME / "synthetic-model").write_bytes(b"synthetic")
        before = up.inventory(fleet.HOME)
        with patch.object(up, "VERSION", "0.1.0"):
            self.install(1)
        self.install(2)
        self.install(2)
        up.change(self.root, True, self.package, lambda _: "ROLLBACK")
        self.assertEqual((self.root / up.EXE).read_bytes(), fixture(revision=1))
        self.assertEqual(before, up.inventory(fleet.HOME))

    def test_unlisted_helper(self):
        for key in ("_internal/extra.dll", "_internal/_tk_data/tool.py", "_internal/x.pyd"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                up.inspect(self.archive(fixture(), {key: fixture()}))

    def test_malformed_package(self):
        for case in [
            dict(body=fixture(0x14C)),
            dict(body=fixture(), extra={"NUL.txt": b""}),
            dict(body=fixture(), extra={"../bad": b""}),
            dict(body=fixture(), wrong=True),
            dict(body=fixture(), version="invalid"),
        ]:
            with self.subTest(case_number=list(case.keys())), self.assertRaises(ValueError):
                up.inspect(self.archive(**case))

    def test_bad_path_rejected_even_with_matching_layout(self):
        for name in ("_internal/../item", "NUL.txt", "file:stream", "_internal/lib."):
            with (
                self.subTest(name=name),
                patch.object(up, "LAYOUT", up.layout_hash([up.EXE, name])),
                self.assertRaisesRegex(ValueError, "Invalid file path"),
            ):
                up.inspect(self.archive(fixture(), {name: b""}))

    def test_consent_does_not_cover_replaced_payload(self):
        self.install(1)

        def replace(_):
            self.archive(fixture(revision=3))
            return "UPDATE"

        with self.assertRaises(ValueError):
            up.change(self.root, False, self.archive(fixture(revision=2)), replace)
        self.assertEqual((self.root / up.EXE).read_bytes(), fixture(revision=1))

    def test_locked_destination_and_truncation(self):
        self.install(1)
        self.install(2)
        original = up.inventory(self.root)
        previous = up.inventory(up.previous(self.root))
        real = Path.rename

        def fail(path, dest):
            if path.name == "stage":
                raise PermissionError("locked")
            return real(path, dest)

        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.install(3)
        self.package.write_bytes(self.package.read_bytes()[:30])
        with self.assertRaises((ValueError, zipfile.BadZipFile)):
            up.change(self.root, False, self.package, lambda _: "UPDATE")
        self.assertEqual(up.inventory(self.root), original)
        self.assertEqual(up.inventory(up.previous(self.root)), previous)

    def test_false_text_never_grants_access(self):
        fleet.save(link.PREFS, {"ai": "false", "mcp_ai": "false", "release": "false"})
        self.assertFalse(link.Session().run("capabilities", {})["ai"])
        with self.assertRaises(ValueError):
            link.Session().run("suite-status", {}, True)

    def test_missing_session_and_future_time(self):
        fleet.save("control.json", {"pause": "manual"})
        with (
            patch.object(fleet.time, "time", return_value=50),
            patch.object(fleet, "autopath", return_value=self.root),
        ):
            for t in (49, 51):
                fleet.save("live.json", {"at": t, "active": ["test"]})
                self.assertFalse(fleet.status()["active"])
                self.assertFalse(link.Session().run("fleet-status", {})["fresh"])

    def test_duplicate_session_command(self):
        a, b = link.Session(), link.Session()
        request = dict(
            id=901,
            jsonrpc="2.0",
            method="tools/call",
            params={"name": "ui_navigate", "arguments": {"route": "help"}},
        )
        first = a.rpc(request)
        self.assertEqual(a.rpc(request), first)
        self.assertEqual(a.run("ui-back", {})["route"], "overview")
        self.assertEqual(b.run("ui-current", {})["route"], "overview")
        self.assertFalse(b.rpc(request)["result"].get("isError", False))
