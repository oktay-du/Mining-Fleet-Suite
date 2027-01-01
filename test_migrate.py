"""Synthetic local migration and GPU supervisor checks."""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import devices
import fleet
import gp102_session as session
import migrate
import nodes
import releases


class Adoption(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = root / "profile"
        self.home.mkdir()
        self.enterContext(patch.object(fleet, "HOME", self.home))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.source = root / "config"
        self.source.write_text(
            "Host lab\n HostName lab.invalid\n User demo\n Port 2222\n IdentityFile ~/.ssh/id_test\nHost remote\n HostName second.invalid\n"
        )
        self.source.chmod(0o600)

    def test_ssh_preview_and_selection(self):
        out = migrate.aliases(self.source, ["lab"])
        target = self.home / "ssh.conf"
        self.assertFalse(target.exists())
        self.assertNotIn("remote", out)
        self.assertIn("lab.invalid", out)
        migrate.aliases(self.source, ["lab"], True)
        self.assertEqual(target.read_text(), out)
        self.assertIn(str(target), devices.options())
        with self.assertRaises(FileExistsError):
            migrate.aliases(self.source, ["remote"], True)
        self.assertEqual(target.read_text(), out)

    def test_no_implicit_hooks_or_defaults(self):
        for value in (
            "Include extra",
            "ProxyCommand bad",
            "Host *",
            "Host lab",
            "Port 0",
            "IdentityFile ~/xssh/id",
            "IdentityFile ~/.ssh/../../bad",
        ):
            self.source.write_text("Host lab\nHostName lab.invalid\n" + value)
            with self.assertRaises(ValueError):
                migrate.aliases(self.source, ["lab"], True)
            self.assertFalse((self.home / "ssh.conf").exists())

    def test_node_hash(self):
        exe = self.home / nodes.EXE
        exe.write_bytes(b"synthetic")
        exe.chmod(0o700)
        digest = releases.digest(exe)
        cfg = dict(exe=str(exe), sha256=digest, setting="keep")
        fleet.save("node.json", cfg)
        with self.assertRaises(ValueError):
            migrate.node("0" * 64, True)
        migrate.node(digest)
        self.assertFalse((self.home / "node-local.json").exists())
        migrate.node(digest, True)
        self.assertEqual(fleet.read("node.json"), cfg)
        self.assertEqual(fleet.read("node-local.json", {})["sha256"], digest)
        exe.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            migrate.node(digest, True)

    def fixture(self):
        folder = self.home / "bin"
        folder.mkdir()
        exe = folder / releases.binary("xmrig")
        data = bytearray(128)
        if releases.WIN:
            data[:2] = b"MZ"
            data[60] = 64
            data[64:70] = b"PE\0\0\x64\x86"
            data[88:90] = b"\x0b\x02"
        else:
            data[:6] = b"\x7fELF\x02\x01"
            data[18:20] = b"\x3e\0"
        exe.write_bytes(data)
        archive = self.home / "fake.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(exe.name, data)
        digest = releases.digest(archive)
        manifest = {"xmrig": dict(asset="sha256:" + digest, sha256=releases.digest(exe))}
        (folder / "versions.json").write_text(json.dumps(manifest))
        return exe, archive, digest

    def test_adoption_without_replacement(self):
        exe, archive, digest = self.fixture()
        before = exe.stat().st_mtime_ns
        migrate.miner("xmrig", archive, digest)
        with self.assertRaises(RuntimeError):
            fleet.verify(["xmrig"])
        migrate.miner("xmrig", archive, digest, True)
        fleet.verify(["xmrig"])
        self.assertEqual(before, exe.stat().st_mtime_ns)
        self.assertEqual(migrate.miner("xmrig", archive, digest, True), "Already verified")

    def test_corrupt_archive_or_modified_executable(self):
        exe, archive, digest = self.fixture()
        exe.write_bytes(b"replacement")
        fleet.save(
            "bin/versions.json",
            {"xmrig": dict(asset="sha256:" + digest, sha256=releases.digest(exe))},
        )
        with self.assertRaisesRegex(ValueError, "differs"):
            migrate.miner("xmrig", archive, digest, True)
        archive.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "checksum"):
            migrate.miner("xmrig", archive, digest, True)
        self.assertFalse(releases.receipt(exe.parent, "xmrig").exists())


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux supervisor")
class SimulatedSensor(unittest.TestCase):
    def test_early_failure_and_thermal_stop(self):
        lib = MagicMock()
        lib.nvmlInit_v2.return_value = lib.nvmlShutdown.return_value = 0
        lib.nvmlDeviceGetHandleByIndex_v2.return_value = 0
        lib.nvmlDeviceGetHandleByPciBusId_v2.return_value = 0

        def name(_handle, buf, _size):
            buf.value = b"1080 Ti"
            return 0

        lib.nvmlDeviceGetName.side_effect = name
        with (
            patch.object(session.ct, "CDLL", return_value=lib),
            patch("pwd.getpwuid") as user,
            patch("os.getgrouplist", return_value=[123]),
            patch("subprocess.Popen") as spawn,
            patch("os.killpg") as kill,
        ):
            user.return_value.pw_gid = 123
            rows = {"0000:00:01.0": "0x1b06"}
            lib.nvmlDeviceGetTemperature.return_value = 1
            with self.assertRaisesRegex(RuntimeError, "NVML"):
                session.supervise(rows, 123, "dummy", "dummy")
            spawn.assert_not_called()
            lib.nvmlShutdown.assert_called_once()

            def temperature(_handle, _index, out):
                out._obj.value = next(samples)
                return 0

            samples = iter([55, 75])
            lib.nvmlDeviceGetTemperature.side_effect = temperature
            spawn.return_value.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, "Temperature limit"):
                session.supervise(rows, 123, "dummy", "dummy")
            kill.assert_called_once_with(spawn.return_value.pid, session.signal.SIGTERM)
            self.assertEqual(lib.nvmlShutdown.call_count, 2)
