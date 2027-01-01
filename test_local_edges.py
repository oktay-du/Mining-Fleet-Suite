"""File, migration, node and operating system boundaries with no external services."""

import ctypes
import io
import os
import runpy
import tarfile
import zipfile
from http.client import HTTPMessage
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import devices
import fleet
import migrate
import nodes
import platform_win
import releases
from test_safety import fixture
from test_workflows import Isolated, mapping


class Local(Isolated):
    def test_alias_requirements(self):
        source = self.home / "aliases"
        for value in ("", "User joe", "Host lab\nPort 22"):
            source.write_text(value)
            with self.assertRaises(ValueError):
                migrate.aliases(source, ["lab"])
        if os.name == "posix":
            source.chmod(0o666)
            with self.assertRaises(PermissionError):
                migrate.aliases(source, ["lab"])
            source.chmod(0o600)
        source.write_text("# note\nHost lab\nHostName rig.invalid\nIdentitiesOnly yes")
        with patch("sys.argv", ["migrate", "ssh", "lab", "--source", str(source), "--apply"]):
            runpy.run_module("migrate", run_name="__main__")
        self.assertIn("Saved", self.out.getvalue())
        path = self.home / "ssh.conf"
        for line in ("Port 0", "HostName --bad"):
            path.write_text(line)
            with self.assertRaises(ValueError):
                devices.options()
        path.write_text("\n# comment\nHost lab")
        with (
            patch.object(releases, "system_tool", return_value="stub"),
            patch("subprocess.run") as proc,
        ):
            proc.return_value.stderr = "unknown host"
            proc.return_value.returncode = 1
            with self.assertRaisesRegex(RuntimeError, "unknown host"):
                devices.ssh(devices.target("lab", "Linux"), "hostname")
        with patch.object(
            devices,
            "ssh",
            return_value="lab\nenabled\nready\nignore\nUNIT=mining-cpu\nnoise\ntotal: 1 H/s",
        ):
            self.assertEqual(mapping(devices.legacy({}, "status"))["active"], ["xmrig"])

    def test_node_confirmation(self):
        exe = self.home / nodes.EXE
        with self.assertRaises(ValueError):
            migrate.node("unknown")
        fleet.save("node.json", {"exe": str(self.home / "wrong")})
        with self.assertRaises(ValueError):
            migrate.node("a" * 64)
        exe.touch()
        exe.chmod(0o700)
        digest = releases.digest(exe)
        nodes.register(exe, fleet.read, fleet.save)
        with patch("sys.argv", ["migrate", "node", digest]):
            migrate.main()
        self.assertIn("Already verified", self.out.getvalue())
        fleet.save("node-local.json", {})
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            migrate.node(digest)

    def test_receipt_conflict_and_growth(self):
        archive = self.home / "release.zip"
        archive.write_bytes(b"x")
        for key, checksum in [("opacrad", ""), ("xmrig", "bad"), ("xmrig", "0" * 64)]:
            with self.assertRaises(ValueError):
                migrate.miner(key, archive, checksum)
        with self.assertRaises(ValueError):
            migrate.miner("xmrig", self.home, "0" * 64)
        folder = self.home / "bin"
        folder.mkdir()
        exe = folder / releases.binary("xmrig")
        exe.write_bytes(
            fixture()
            if releases.WIN
            else b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\0" + bytes(44)
        )
        with zipfile.ZipFile(archive, "w") as z:
            z.write(exe, exe.name)
        digest = releases.digest(archive)
        fleet.save(
            "bin/versions.json",
            {"xmrig": dict(asset="sha256:" + digest, sha256=releases.digest(exe))},
        )
        original = Path.open

        def growing(path, *args, **kwargs):
            if path == archive:
                return io.BytesIO(bytes(4096))
            return original(path, *args, **kwargs)

        with (
            patch.object(releases, "LIMIT", 1024),
            patch.object(Path, "open", growing),
            self.assertRaisesRegex(ValueError, "exceeds"),
        ):
            migrate.miner("xmrig", archive, digest)
        releases.receipt(folder, "xmrig").write_text("conflict")
        with (
            patch("sys.argv", ["migrate", "miner", "xmrig", str(archive), digest]),
            self.assertRaisesRegex(ValueError, "Conflicting"),
        ):
            migrate.main()

    def test_archive_member_validation(self):
        target = self.home / "tool"
        archive = self.home / "demo.tar.gz"

        def pack(body):
            with tarfile.open(archive, "w:gz") as tar:
                t = tarfile.TarInfo("tool")
                t.size = len(body)
                tar.addfile(tarfile.TarInfo("readme"))
                tar.addfile(t, io.BytesIO(body))

        pack(b"")
        with self.assertRaisesRegex(ValueError, "size"):
            releases.unpack(archive, target)
        pack(fixture())
        with patch.object(releases, "LIMIT", 1), self.assertRaisesRegex(ValueError, "budget"):
            releases.unpack(archive, target)
        for stream in (None, io.BytesIO(b"short")):
            with (
                patch.object(tarfile.TarFile, "extractfile", return_value=stream),
                self.assertRaises(ValueError),
            ):
                releases.unpack(archive, target)
        target.unlink(missing_ok=True)
        with patch.object(releases, "WIN", True):
            releases.unpack(archive, target)
        self.assertEqual(target.read_bytes(), fixture())
        with patch.object(zipfile.ZipFile, "infolist", return_value=[None] * 20001):
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("tool", b"")
            with self.assertRaisesRegex(ValueError, "entries"):
                releases.unpack(archive, target)

    def test_metadata_and_redirect(self):
        import urllib.request

        with patch.object(releases.platform, "machine", return_value="arm"):
            with self.assertRaises(ValueError):
                releases.latest("xmrig")
        with (
            patch.object(releases, "fetch", return_value=io.BytesIO(b'{"draft":true}')),
            self.assertRaises(ValueError),
        ):
            releases.latest("xmrig")
        with patch.object(urllib.request, "build_opener") as opener:
            releases.fetch("https://api.github.com/example")
            opener.return_value.open.assert_called_once()
        handler = releases.ReleaseRedirect()
        req = urllib.request.Request("https://api.github.com/example")
        with self.assertRaises(ValueError):
            handler.redirect_request(
                req, io.BytesIO(), 302, "", HTTPMessage(), "http://example.invalid"
            )
        with patch.object(
            urllib.request.HTTPRedirectHandler, "redirect_request", return_value=None
        ):
            self.assertIsNone(
                handler.redirect_request(
                    req, io.BytesIO(), 302, "", HTTPMessage(), "https://github.com/test"
                )
            )

    def test_permissions_and_missing_tools(self):
        with self.assertRaises(ValueError):
            releases.checked_file(self.home)
        if os.name == "posix":
            sample = self.home / "demo"
            sample.touch()
            sample.chmod(0o666)
            with self.assertRaises(PermissionError):
                releases.checked_file(sample)
            with (
                patch.object(Path, "is_file", return_value=False),
                self.assertRaises(FileNotFoundError),
            ):
                releases.system_tool("ip")
            with (
                patch.object(Path, "stat", return_value=SimpleNamespace(st_uid=0, st_mode=0)),
                patch.object(Path, "resolve", return_value=self.home),
                self.assertRaises(ValueError),
            ):
                releases.trusted_root(self.home)
            with self.assertRaises(OSError):
                platform_win.own_miner_processes()
        with patch.object(releases, "os", SimpleNamespace(name="other")):
            self.assertEqual(
                releases.checked_file(Path(__file__).absolute()),
                releases.digest(Path(__file__)),
            )

    def test_windows_resolution(self):
        def locate(buf, size):
            self.assertGreater(size, 10)
            buf.value = str(self.home)
            return len(buf.value)

        def program_files(*args):
            args[-1].value = str(self.home)
            return 0

        with (
            patch.object(releases, "os", SimpleNamespace(name="nt", environ={})),
            patch.object(ctypes, "windll", create=True) as api,
        ):
            get = api.kernel32.GetSystemDirectoryW
            get.return_value = 0
            with self.assertRaises(OSError):
                releases.system_tool("ssh")
            with self.assertRaises(ValueError):
                releases.system_tool("other")
            get.side_effect = locate
            with self.assertRaises(FileNotFoundError):
                releases.system_tool("ssh")
            with self.assertRaises(FileNotFoundError):
                releases.system_tool("nvidia-smi")
            api.shell32.SHGetFolderPathW.side_effect = program_files
            path = self.home / "NVIDIA Corporation/NVSMI/nvidia-smi.exe"
            path.parent.mkdir(parents=True)
            path.touch()
            self.assertEqual(releases.system_tool("nvidia-smi"), str(path))
            (self.home / "tasklist.exe").touch()
            self.assertEqual(releases.clean_environment()["PATH"], str(self.home))
            with self.assertRaises(ValueError):
                releases.reject_links(self.home / "bad:stream")
        with (
            patch.object(platform_win, "os", SimpleNamespace(name="nt")),
            patch.object(ctypes, "WinDLL", create=True) as lib,
            patch.object(ctypes, "WinError", create=True, side_effect=OSError),
            patch.object(ctypes, "get_last_error", create=True, return_value=5),
        ):
            lib.return_value.CreateJobObjectW.return_value = 0
            with self.assertRaises(OSError):
                platform_win.own_miner_processes()

    def test_platform_process_ownership(self):
        with (
            patch.object(releases, "system_tool", side_effect=str),
            patch("subprocess.check_output") as query,
            patch.object(nodes.sp, "CREATE_NO_WINDOW", 0, create=True),
        ):
            with patch.object(nodes, "os", SimpleNamespace(name="nt")):
                query.return_value = '"opacrad.exe","15","Console"'
                self.assertEqual(nodes.programs(), {15})
                query.return_value = "TCP 127.0.0.1:29961 0.0.0.0:0 LISTENING 15"
                self.assertTrue(nodes.owns_port(15))
            with patch.object(nodes, "os", SimpleNamespace(name="posix")):
                path = self.home / "123/comm"
                path.parent.mkdir()
                path.write_text(nodes.EXE)
                with patch.object(
                    Path,
                    "glob",
                    return_value=[path, self.home / "missing", self.home / "config.json"],
                ):
                    self.assertEqual(nodes.programs(), {123})
                query.return_value = "LISTEN 1 127.0.0.1:29961 process pid=123,"
                self.assertTrue(nodes.owns_port(123))
                query.side_effect = OSError()
                self.assertFalse(nodes.owns_port(123))
                self.assertFalse(nodes.owns_port(None))

    def test_node_stop_refusals_and_delayed_exit(self):
        with self.assertRaises(ValueError):
            nodes.register(self.home, fleet.read, fleet.save)
        with (
            patch.object(nodes, "programs", return_value=set()) as processes,
            patch.object(nodes, "rpc", side_effect=OSError()) as rpc,
            patch("time.sleep"),
        ):
            self.assertEqual(fleet.action("node-status")["state"], "offline")
            with self.assertRaises(ValueError):
                fleet.action("node-start")
            with self.assertRaises(ValueError):
                nodes.control("bogus", fleet.read, fleet.save)
            exe = self.home / nodes.EXE
            exe.touch()
            exe.chmod(0o700)
            nodes.register(exe, fleet.read, fleet.save)
            with (
                patch("subprocess.Popen") as child,
                self.assertRaisesRegex(RuntimeError, "exited"),
            ):
                child.return_value.pid = 1
                child.return_value.poll.return_value = 1
                fleet.action("node-start")
            processes.return_value = {1}
            with (
                patch.object(nodes, "status", return_value={"managed": True}),
                patch.object(nodes, "owns_port", return_value=True),
            ):
                rpc.side_effect = None
                rpc.return_value = {"active": True}
                with self.assertRaisesRegex(RuntimeError, "Stop mining"):
                    fleet.action("node-stop")
                rpc.return_value = {}
                self.assertIn("later", fleet.action("node-stop")["state"])

    def test_legacy_toggle_and_relative_path(self):
        with self.assertRaises(ValueError):
            releases.reject_links(Path("relative"))
        with patch.object(devices, "ssh", return_value="") as ssh:
            devices.legacy({}, "auto-on")
            self.assertIn("enable", ssh.call_args.args[1])
