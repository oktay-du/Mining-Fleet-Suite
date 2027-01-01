"""Detection, coexistence and safe selection with disposable local directories."""

import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fleet_discovery as scan
import matrix_updater as up
from test_safety import fixture
from test_workflows import Isolated


class Discovery(Isolated):
    def setUp(self):
        super().setUp()
        self.profile = self.home / ".mining-suite"
        self.default = self.home / "Programs" / up.NAME
        self.custom = self.home / "Ältere Apps" / "Meine Flotte"
        for key, value in (("PROFILE", self.profile), ("DEFAULT", self.default)):
            self.enterContext(patch.object(up, key, value))
        self.enterContext(patch.object(sys, "executable", str(self.home / "Updater.exe")))
        self.enterContext(patch.object(scan, "volumes", return_value=[Path(self.home.anchor)]))

    def stub(self, directory, marked=True):
        directory.mkdir(parents=True)
        (directory / up.EXE).write_bytes(fixture())
        if marked:
            (directory / up.MARK).write_text("{}")
        else:
            (directory / "_internal").mkdir()

    def test_no_automatic_install_over_profile(self):
        with (
            patch.object(scan, "volumes", return_value=[]),
            patch.object(up, "os", SimpleNamespace(name="posix")),
        ):
            self.assertEqual(up.locate(), (self.default, []))
            self.profile.mkdir()
            self.assertEqual(up.locate(), (None, []))

    def test_two_choices(self):
        with (
            patch.object(scan, "search", return_value=([self.default, self.custom], True)),
            patch.object(up, "os", SimpleNamespace(name="nt")),
        ):
            self.stub(self.default)
            self.stub(self.custom)
            with (
                patch.object(up, "change", return_value=True) as change,
                patch.object(up, "shortcuts"),
                patch("builtins.input", side_effect=["1", "8", "11", "1", "0"]),
            ):
                up.menu(*up.locate())
                change.assert_called_once_with(self.custom, False)
            with (
                patch.object(sys, "argv", ["updater", "--check"]),
                self.assertRaisesRegex(ValueError, "--root"),
            ):
                up.main()
            self.assertIn("Suchlimit", self.out.getvalue())

    def test_deep_and_renamed(self):
        self.stub(self.custom, False)
        self.stub(self.profile / "old")
        self.stub(self.home / "X.previous")
        self.stub(self.home / "Y.vorher")
        self.stub(self.home / "Standalone")
        (self.home / "Standalone" / up.MARK).unlink()
        self.assertEqual(up.select(str(self.custom)), self.custom)
        up.checkpath(self.custom)
        self.assertEqual(up.previous(self.custom).name, "Meine Flotte.previous")
        with self.assertRaises(ValueError):
            up.snapshot_install(self.custom)
        with (
            patch.object(scan, "volumes", return_value=[]),
            patch.object(up, "os", SimpleNamespace(name="posix")),
        ):
            self.assertEqual(up.locate(True), (self.custom, [self.custom]))
        with (
            patch("builtins.input", side_effect=["1", "0"]),
            patch.object(up, "change", return_value=True) as change,
            patch.object(up, "shortcuts") as shortcuts,
        ):
            up.menu(self.custom, [self.custom])
            change.assert_called_once()
            shortcuts.assert_called_once_with(self.custom)

    def test_missing_choice(self):
        with (
            patch("builtins.input", side_effect=["1", "0"]),
            patch.object(up, "change") as change,
        ):
            up.menu(self.custom, [self.custom])
            change.assert_not_called()

    def test_limits_and_inaccessible(self):
        self.stub(self.custom)
        self.stub(self.default)
        self.assertEqual(scan.search([self.home], self.profile, limit=1), ([], True))
        self.assertEqual(scan.search([self.home], self.profile, seconds=0), ([], True))
        with patch.object(scan.time, "monotonic", side_effect=[0, 0, 20]):
            self.assertEqual(scan.search([self.home], self.profile), ([], True))
        with patch.object(scan.os, "scandir", side_effect=PermissionError):
            self.assertEqual(scan.search([self.home], self.profile), ([], False))
        self.assertEqual(
            scan.search([self.profile, self.home, self.home, Path("relative")], self.profile)[
                0
            ].count(self.default),
            1,
        )

    def test_mock_volume_boundary(self):
        entries = MagicMock()

        def entry(name, flags=0):
            return SimpleNamespace(
                name=name,
                is_dir=lambda **k: True,
                is_file=lambda **k: True,
                stat=lambda **k: SimpleNamespace(st_file_attributes=flags),
            )

        entries.__enter__.return_value = [
            entry("Users"),
            entry("Junction", 1024),
            entry(up.EXE, 1024),
            entry(up.MARK),
        ]
        with patch.object(scan.os, "scandir", return_value=entries):
            self.assertEqual(scan.search([Path(self.home.anchor)], self.profile), ([], False))

    def test_new_target(self):
        with (
            patch.object(up, "change", return_value=True),
            patch.object(up, "shortcuts"),
            patch("builtins.input", side_effect=["1", "0"]),
        ):
            hits = []
            up.menu(self.default, hits)
            self.assertEqual(hits, [self.default])


class LocalVolumes(Isolated):
    def test_volume_types(self):
        with patch.object(scan, "os", SimpleNamespace(name="posix")):
            self.assertEqual(scan.volumes(), [])
        with (
            patch.object(scan, "os", SimpleNamespace(name="nt")),
            patch.object(ctypes, "windll", create=True) as api,
        ):
            api.kernel32.GetLogicalDrives.return_value = 12
            api.kernel32.GetDriveTypeW.side_effect = [3, 4]
            self.assertEqual(scan.volumes(), [Path("C:\\")])
