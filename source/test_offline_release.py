"""Installer invariants with separate program files and synthetic user data."""

import json
from unittest.mock import patch

import matrix_updater as up
from test_safety import fixture
from test_workflows import Isolated


class OfflineRelease(Isolated):
    def setUp(self):
        super().setUp()
        self.root = self.home / "Apps mit Ü" / up.NAME
        self.root.mkdir(parents=True)
        self.profile = self.home / ".mining-suite"
        self.profile.mkdir()
        self.enterContext(patch.object(up, "PROFILE", self.profile))
        self.enterContext(patch.object(up, "LAYOUT", up.layout_hash([up.EXE])))
        self.package = self.home / "desktop.zip"
        src = self.home / "desktop"
        src.mkdir()
        (src / up.EXE).write_bytes(fixture(revision=2))
        up.pack(src, self.package)
        (self.root / up.EXE).write_bytes(fixture(revision=1))
        self.old = up.inventory(self.root)
        self.enterContext(
            patch.object(
                up, "PORTABLE_R3", up.digest(json.dumps(self.old, sort_keys=True).encode())
            )
        )

    def test_portable_upgrade_repeat_and_restore(self):
        for name in (
            "config.json",
            "desktop-ui.json",
            "devices.json",
            "control.json",
            "ssh.conf",
        ):
            (self.profile / name).write_bytes(b"unchanged")
        before = up.inventory(self.profile)
        self.assertEqual(
            up.plan(self.root, False, self.package), ("Update", "0.1.2", up.VERSION)
        )
        for result in (True, False):
            self.assertIs(up.change(self.root, False, self.package, lambda _: "UPDATE"), result)
            self.assertEqual(up.inventory(up.previous(self.root)), self.old)
            self.assertEqual(up.inventory(self.profile), before)
        self.assertEqual(up.installed(self.root), up.VERSION)
        self.assertTrue(up.change(self.root, True, self.package, lambda _: "ROLLBACK"))
        self.assertEqual(up.inventory(self.root), self.old)
        self.assertFalse((self.root / up.MARK).exists())
        self.assertEqual(up.inventory(self.profile), before)

    def test_modified_portable_or_profile_destination_blocked(self):
        (self.root / "extra.txt").write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "Unbekannter"):
            up.plan(self.root, False, self.package)
        with self.assertRaisesRegex(ValueError, "mining-suite"):
            up.plan(self.profile / up.NAME, False, self.package)
        self.assertEqual((self.root / "extra.txt").read_bytes(), b"keep")

    def test_changed_destination_after_prompt(self):
        def alter(_):
            (self.root / "note.txt").write_bytes(b"keep")
            return "UPDATE"

        with self.assertRaises(ValueError):
            up.change(self.root, False, self.package, alter)
        self.assertFalse(up.previous(self.root).exists())
        self.assertEqual((self.root / "note.txt").read_bytes(), b"keep")
