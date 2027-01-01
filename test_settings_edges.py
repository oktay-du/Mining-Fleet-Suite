"""Check device snapshots, controller changes and offline package handling."""

import codecs
import io
import os
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import devices
import drivers as d
import fleet
import optimizer as o
import releases
from test_driver_edges import digest
from test_workflows import Isolated


class Response(io.BytesIO):
    url = "https://example.invalid"


class Settings(Isolated):
    def setUp(self):
        super().setUp()
        self.gpu = o.card("a", "10de", "1c03", "", "GTX 1060 6GB", "nvidia")
        self.info: dict = dict(
            cards=[self.gpu],
            arch="amd64",
            os="Linux",
            wsl=False,
            source=True,
            pascal_ready=False,
            group={},
            config=self.cfg,
            boot="nvidia",
            managed=["a"],
            app=False,
            mining=False,
            fingerprint="x",
            legacy=False,
        )
        self.req = dict(
            task="apply", app=False, mining=False, fingerprint="x", boot="nvidia", bus="a"
        )

    def test_profiles(self):
        for key, reason in [
            ("ginza", "PCI"),
            ("aar", "TU102"),
            ("cmp170", "CMP"),
            ("rtx2060", "Laptop"),
            ("p2p", "multiple"),
        ]:
            project = o.INDEX[key]
            card = dict(self.gpu, family=project["families"][0])
            self.assertIn(
                reason,
                o.reason(
                    project,
                    card,
                    dict(self.info, os="Windows" if "W" in project["os"] else "Linux"),
                ),
            )
        rs = o.INDEX["rs"]
        self.assertIn("Pascal", o.reason(rs, dict(self.gpu, code="2182"), self.info))
        self.assertIn("verified", o.reason(rs, self.gpu, dict(self.info, pascal_ready=True)))
        self.assertIn("tested", o.reason(rs, self.gpu, dict(self.info, arch="arm")))

    def test_inventory_failure_modes(self):
        reg = MagicMock()
        reg.QueryInfoKey.return_value = (0, 1)
        reg.EnumValue.return_value = ("key", "bad")
        reg.QueryValueEx.side_effect = OSError
        with (
            patch.dict(sys.modules, winreg=reg),
            patch.object(o, "os", SimpleNamespace(name="nt")),
            patch.object(d, "run", side_effect=RuntimeError),
            patch.object(o.shutil, "which", return_value=True),
        ):
            self.assertEqual(o.cards(), [])
            reg.OpenKey.side_effect = OSError
            self.assertEqual(o.cards(), [])
        with (
            patch.object(o, "os", SimpleNamespace(name="posix")),
            patch.object(d, "bindings", return_value=[dict(PCI="a", Driver="unbound")]),
            patch.object(d, "read", return_value=""),
            patch.object(o.shutil, "which", return_value=None),
        ):
            self.assertEqual(o.cards()[0]["bus"], "a")

    def test_legacy_snapshot(self):
        fleet.save("legacy.json", dict(managed=True))
        with (
            patch.object(o, "cards", return_value=[self.gpu]),
            patch.object(d, "bindings", return_value=[dict(GPU="GTX 1060 6GB")]),
            patch.object(d, "read", return_value=""),
            patch.object(o.gp102, "ready", return_value=True),
            patch.object(d, "run", return_value="75"),
            patch.object(o.sp, "run") as run,
            patch.object(releases, "system_tool", side_effect=str),
            patch.object(o.platform, "system", return_value="Linux"),
        ):
            run.return_value.returncode = 0
            info = o.inventory()
            self.assertTrue(info["mining"] and info["pascal_ready"])
            self.assertEqual(info.get("temp"), 75)

    def test_package_checks(self):
        asset = dict(
            sha="sha256:" + digest(b"data"),
            name="file",
            url="https://github.com/test/test/releases/download/v1/file",
            size=4,
        )
        with (
            patch.dict(o.MODELS["assets"], {"curve-Linux": asset, "curve-Windows": asset}),
            patch.object(releases, "fetch") as fetch,
        ):

            def get():
                return o.portable("curve", "Linux", True)

            with patch.dict(asset, size=-1), self.assertRaisesRegex(ValueError, "metadata"):
                get()
            with (
                patch.object(
                    Path, "resolve", side_effect=[self.home / "redirect", self.home, self.home]
                ),
                self.assertRaisesRegex(ValueError, "directory"),
            ):
                get()
            with (
                patch.object(o.shutil, "disk_usage", return_value=SimpleNamespace(free=1)),
                self.assertRaisesRegex(RuntimeError, "space"),
            ):
                get()
            with patch.dict(asset, url="invalid"), self.assertRaisesRegex(ValueError, "source"):
                get()
            fetch.assert_not_called()
            fetch.return_value = Response(b"data")
            fetch.return_value.url = "http://example.invalid"
            with self.assertRaisesRegex(ValueError, "redirect"):
                get()
            fetch.return_value = Response(b"data")
            self.assertIn("Open setup", o.portable("curve", "Windows", False))
            for folder in [True, False]:
                buf = io.BytesIO()
                with tarfile.open(mode="w:xz", fileobj=buf) as tf:
                    entry = tarfile.TarInfo("greencurve/greencurve")
                    if folder:
                        entry.type = tarfile.DIRTYPE
                    else:
                        entry.size = 4
                    tf.addfile(entry, io.BytesIO(b"test"))
                data = buf.getvalue()
                asset.update(size=len(data), sha="sha256:" + digest(data))
                fetch.side_effect = lambda url: Response(data)
                if folder:
                    with self.assertRaisesRegex(ValueError, "Unexpected"):
                        get()
                else:
                    with (
                        patch.object(tarfile.TarFile, "extractfile", return_value=None),
                        self.assertRaisesRegex(ValueError, "Unreadable"),
                    ):
                        get()
                    self.assertEqual(Path(get()).read_bytes(), b"test")

    def test_desktop_autostart(self):
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.home)):
            self.assertTrue(o.app_path().is_relative_to(self.home))
            for exe in ["%value", "$value"]:
                with patch.object(fleet, "RUN", [exe]), self.assertRaises(ValueError):
                    o.app_start(True)

        def encoding(key):
            return codecs.lookup("utf8") if key == "mbcs" else None

        codecs.register(encoding)
        self.addCleanup(codecs.unregister, encoding)
        with (
            patch.object(fleet, "WIN", True),
            patch.object(fleet, "autopath", return_value=self.home / "start.cmd"),
            patch.object(fleet, "RUN", [str(self.home / "python.exe"), "desktop.py"]),
        ):
            for exists in [False, True]:
                if exists:
                    (self.home / "pythonw.exe").touch()
                o.app_start(True)
                self.assertEqual("pythonw.exe" in o.app_path().read_text(), exists)
                o.app_start(False)
                self.assertFalse(o.app_path().exists())

    def test_send_and_configure(self):
        group = dict(master="sample", revision=1, role="Slave")
        with (
            patch.object(o, "inventory", return_value=self.info),
            patch.object(fleet, "synchronize", return_value=group),
            patch.object(devices, "remote", return_value="received") as remote,
            patch.object(fleet, "configure", return_value="saved") as save,
        ):
            with self.assertRaisesRegex(ValueError, "snapshot"):
                o.send(None, "configure")
            with self.assertRaisesRegex(ValueError, "Missing device"):
                self.info["config"] = None
                o.send(None, "configure", self.info, config=self.cfg)
            self.info["config"] = self.cfg
            self.assertEqual(o.send(None, "configure", self.info, config=self.cfg), "saved")
            fleet.save("cluster.json", dict(id="test"))
            self.info["group"] = group
            with self.assertRaisesRegex(ValueError, "Only"):
                o.send("host", "configure", self.info)
            group["role"] = "Master"
            changed = dict(self.cfg)
            changed[next(iter(fleet.syncmesh.FIELDS))] = "different"
            self.assertEqual(o.send("host", "configure", self.info, config=changed), "received")
            with self.assertRaisesRegex(ValueError, "shared"):
                o.execute(remote.call_args.args[-1])
            save.assert_called_once()

    def test_install_revalidation(self):
        req: dict = dict(task="install", bus="a", fingerprint="x", keys=["rs"])
        with (
            patch.object(o, "inventory", return_value=self.info),
            patch.object(fleet, "action", return_value={"Installation": "prepared"}) as action,
            patch.object(o, "portable", return_value="offline") as package,
        ):
            self.assertIn("prepared", o.execute(req))
            action.assert_called_once_with("driver-install")
            group = dict(master="test", revision=2)
            with (
                patch.object(o, "current_group", return_value=group),
                patch.object(fleet, "synchronize", return_value=group) as sync,
            ):
                req.update(group, keys=["curve"])
                self.assertIn("offline", o.execute(req))
                sync.return_value = dict(group, revision=3)
                with self.assertRaisesRegex(RuntimeError, "aborted"):
                    o.execute(req)
                package.assert_called_once()

    def test_switch_and_fallback(self):
        req = dict(self.req, boot="nvidia_rs", reboot=True, mining=True, temp=65)
        with (
            patch.object(o, "inventory", return_value=self.info) as snapshot,
            patch.object(d, "run", return_value="1") as run,
            patch.object(d, "ready", return_value=False) as ready,
            patch.object(fleet, "action") as action,
        ):
            for field, value in [("task", "bad"), ("mining", 1), ("reboot", 1)]:
                with self.assertRaises(ValueError):
                    o.execute(dict(req, **{field: value}))
            with self.assertRaisesRegex(ValueError, "Prepare"):
                o.execute(req)
            ready.return_value = True
            self.info.update(legacy=True)
            with self.assertRaisesRegex(ValueError, "cutoff"):
                o.execute(req)
            self.info.update(temp=70)
            run.return_value = "70"
            snapshot.side_effect = [self.info, req]
            self.assertIn("restart requested", o.execute(req))
            run.assert_any_call("sudo", "-n", "systemctl", "enable", o.SERVICE)
            run.assert_any_call("sudo", "-n", "unlink", d.MARKER)
            run.assert_called_with("sudo", "-n", "shutdown", "-r", "+1", "Mining Fleet")
            snapshot.side_effect = [dict(self.info, boot="nvidia_rs", legacy=False), self.req]
            self.assertIn("next boot", o.execute(self.req))
            action.assert_called_once_with("driver-stock")
