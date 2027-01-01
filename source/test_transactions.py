"""Simulated worker lifecycles, release rollback and build inputs."""

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fleet
import releases
from test_safety import fixture
from test_workflows import Isolated


class Runner(Isolated):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(fleet, "check_external"))
        self.enterContext(patch.object(fleet, "check_shared_gpu"))
        self.verify = self.enterContext(patch.object(fleet, "verify"))
        self.spawn = self.enterContext(patch("subprocess.Popen"))
        self.child = self.spawn.return_value
        self.child.poll.return_value = None

        def inline(*, target, args, daemon):
            self.assertTrue(daemon)
            thread = MagicMock()
            thread.start.side_effect = lambda: target(*args)
            return thread

        self.enterContext(patch("threading.Thread", side_effect=inline))

    def test_runner_samples_and_stop(self):
        fleet.save("control.json", dict(id="test", profile="normal"))
        self.child.stdout = io.StringIO("Hashrate 2 MH/s A:3 R:1\naccepted\nrejected\n")

        def stop(_):
            snapshot = fleet.read("live.json", {})
            self.assertEqual(snapshot["active"], ["xmrig"])
            stats = snapshot["stats"]["xmrig"]
            self.assertEqual((stats["hs"], stats["accepted"], stats["rejected"]), (2e6, 4, 2))
            fleet.save("control.json", dict(pause="manual"))

        with patch("time.sleep", side_effect=stop):
            fleet.run("stale")
            self.spawn.assert_not_called()
            fleet.run("test")
        self.child.terminate.assert_called_once()
        self.assertEqual(fleet.read("live.json", {})["active"], [])
        self.verify.assert_called_with(["xmrig"])

    def test_timeout_forces_cleanup(self):
        self.child.wait.side_effect = [subprocess.TimeoutExpired("fake", 3), 0]
        fleet.shutdown({"fake": self.child})
        self.child.terminate.assert_called_once()
        self.child.kill.assert_called_once()
        self.assertEqual(self.child.wait.call_count, 2)

    def test_cpu_stress_does_not_publish(self):
        self.child.stdout = io.StringIO("huge pages 100%\ntotal: 1 kH/s\ntotal: 3 kH/s\n")
        with patch("time.monotonic", side_effect=[0, 1, 2, 3, 40]):
            result = fleet.benchmark([1])
        self.assertEqual(result["results"][0]["median_hs"], 2000)
        self.assertEqual(fleet.read("stress.json", {})["pools"], [])
        self.assertEqual(fleet.config(), self.cfg)
        self.child.terminate.assert_called_once()

    def test_insufficient_samples_do_not_replace_config(self):
        self.child.stdout = io.StringIO("total: 23 H/s\n")
        with (
            patch("time.monotonic", side_effect=[0, 1, 40]),
            self.assertRaisesRegex(RuntimeError, "Too few"),
        ):
            fleet.benchmark([1])
        self.assertEqual(fleet.read("bench.json"), {"pending": True})
        self.assertEqual(fleet.config(), self.cfg)
        self.child.terminate.assert_called_once()

    def test_gpu_sample_accounting(self):
        fleet.save("config.json", dict(self.cfg, gpu="srb"))
        self.child.stdout = io.StringIO(
            "total: 2 MH/s P:40W A:5 R:1\nHashrate 4 MH/s 60 W\nshare accepted\nshare rejected\n"
        )
        with patch("time.monotonic", side_effect=[0, 1, 2, 3, 4, 181]):
            result = fleet.gpu_benchmark()
        self.assertEqual(result["median_hs"], 3e6)
        self.assertEqual(result["watts"], 50)
        self.assertEqual((result["accepted"], result["rejected"]), (6, 2))
        self.assertEqual(fleet.read("gpu-bench.json"), result)
        self.child.terminate.assert_called_once()

    def test_gpu_cancellation_does_not_publish(self):
        fleet.save("config.json", dict(self.cfg, gpu="srb"))
        self.child.stdout = io.StringIO("")
        with (
            patch.object(
                fleet, "check_shared_gpu", side_effect=[None, RuntimeError("reserved")]
            ),
            self.assertRaisesRegex(RuntimeError, "reserved"),
        ):
            fleet.gpu_benchmark()
        self.child.terminate.assert_called_once()
        self.assertFalse((self.home / "gpu-bench.json").exists())


class ReleaseWorkflow(Isolated):
    def setUp(self):
        super().setUp()
        self.folder = self.home / "bin"
        self.folder.mkdir()
        self.exe = self.folder / releases.binary("xmrig")
        self.record = releases.receipt(self.folder, "xmrig")
        self.manifest = self.folder / "versions.json"
        self.exe.write_bytes(b"old")
        self.record.write_text("old")
        self.manifest.write_text("{}")
        archive = self.home / "test.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr(
                "test/" + self.exe.name,
                fixture()
                if releases.WIN
                else b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00" + bytes(44),
            )
        self.payload = archive.read_bytes()
        filename = "xmrig-1.0-" + (
            "windows-x64.zip" if releases.WIN else "linux-static-x64.tar.gz"
        )
        self.asset = dict(
            name=filename,
            digest="sha256:" + releases.digest(archive),
            size=len(self.payload),
            browser_download_url="https://github.com/xmrig/xmrig/releases/download/v1/"
            + filename,
        )
        self.enterContext(patch("platform.machine", return_value="x86_64"))
        self.enterContext(
            patch("platform.system", return_value="Windows" if releases.WIN else "Linux")
        )
        self.fetch = self.enterContext(
            patch.object(releases, "fetch", side_effect=self.download)
        )

    def download(self, url):
        if url.startswith("https://api.github.com/"):
            return io.BytesIO(
                json.dumps(
                    dict(tag_name="v1", draft=False, prerelease=False, assets=[self.asset])
                ).encode()
            )
        self.assertEqual(url, self.asset["browser_download_url"])
        return io.BytesIO(self.payload)

    def test_check_install_and_idempotence(self):
        self.assertEqual(fleet.action("check"), {"xmrig": "v1 available"})
        self.assertEqual(self.exe.read_bytes(), b"old")
        self.assertEqual(fleet.action("update"), {"xmrig": "v1 installed"})
        fleet.verify(["xmrig"])
        self.assertEqual(self.record.read_text(), releases.digest(self.exe))
        self.assertEqual(fleet.action("update"), {"xmrig": "v1 current"})
        self.assertEqual(self.fetch.call_count, 4)

    def test_partial_commit_restores_all_three_files(self):
        original = Path.replace

        def fail_manifest(src, dest):
            if dest == self.manifest:
                raise PermissionError("locked")
            return original(src, dest)

        with (
            patch.object(Path, "replace", fail_manifest),
            self.assertRaisesRegex(PermissionError, "locked"),
        ):
            fleet.action("update")
        self.assertEqual(self.exe.read_bytes(), b"old")
        self.assertEqual(self.record.read_text(), "old")
        self.assertEqual(self.manifest.read_text(), "{}")
        self.assertEqual(set(self.folder.iterdir()), {self.exe, self.manifest})

    def test_size_and_digest_mismatch(self):
        original = self.payload
        for payload in [original + b"!", original[:-1], bytes(len(original))]:
            self.payload = payload
            with self.assertRaises(ValueError):
                fleet.action("update")
            self.assertEqual(self.record.read_text(), "old")
            self.assertEqual(self.exe.read_bytes(), b"old")
        del self.asset["digest"]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            fleet.action("check")

    def test_archive_rejects_duplicate_member(self):
        archive = self.home / "ambiguous.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for prefix in ("one", "two"):
                z.writestr(prefix + "/" + self.exe.name, b"demo")
        with self.assertRaises(ValueError):
            releases.unpack(archive, self.home / self.exe.name)
        self.assertFalse((self.home / self.exe.name).exists())

    def test_linux_pins_and_unsupported_builds(self):
        import build_linux

        with (
            patch.object(build_linux.platform, "system", return_value="other"),
            patch.dict(sys.modules, {"PyInstaller.__main__": MagicMock()}),
            self.assertRaisesRegex(RuntimeError, "Linux x64"),
        ):
            build_linux.build(self.home)
        (self.home / "libpython3.13.so.1.0").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "libpython3.13"):
            build_linux.verify_runtime(self.home)

    def test_notices_require_all_three_sources(self):
        import build_notices as notices

        env = self.home
        (env / "security/notices").mkdir(parents=True)
        (env / "licenses").mkdir()
        files = [
            env / "LICENSE.txt",
            env / "security/notices/tk.txt",
            env / "security/notices/tcl.txt",
            env / "licenses/COPYING.txt",
        ]
        for f in files:
            f.write_text("License " + f.name + " " * 501)

        class LicenseEntry:
            def __str__(self):
                return "dist/licenses/COPYING.txt"

            def locate(self):
                return files[3]

        entry = LicenseEntry()
        pkg = MagicMock(version="6.22.3", files=[entry])
        with (
            patch.object(notices, "distribution", return_value=pkg),
            patch.object(notices, "__file__", str(env / "build_notices.py")),
            patch.object(
                notices,
                "sys",
                version_info=(3, 14, 11),
                version="3.14.11",
                base_prefix=str(env),
            ),
        ):
            text = notices.collect()
            for f in files:
                self.assertIn(f.name, text)
            files[1].write_text("truncated")
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                notices.collect()
            pkg.version = "other"
            with self.assertRaisesRegex(ValueError, "PyInstaller"):
                notices.collect()


class BuildBoundaries(Isolated):
    def test_driver_archive_hash_and_member_guards(self):
        import tarfile

        import drivers

        with (
            patch.object(drivers, "BASE", self.home / "base"),
            patch.object(drivers, "bindings", return_value=[]),
            patch.object(drivers, "ready", return_value=False),
            patch.object(drivers, "preflight"),
            patch.object(Path, "home", return_value=self.home),
            patch.object(drivers, "run") as run,
            patch.object(releases, "fetch", return_value=io.BytesIO(b"corrupt")) as fetch,
        ):
            with self.assertRaisesRegex(ValueError, "mismatch"):
                drivers.install()
            archive = self.home / "fake.tar.gz"
            with tarfile.open(archive, "w:gz") as bundle:
                member = tarfile.TarInfo("link")
                member.type = tarfile.SYMTYPE
                member.linkname = "elsewhere"
                bundle.addfile(member)
            fetch.return_value = io.BytesIO(archive.read_bytes())
            with (
                patch.object(drivers, "DIGEST", drivers.digest(archive)),
                self.assertRaisesRegex(ValueError, "Unsafe driver archive|safe TAR"),
            ):
                drivers.install()
            run.assert_not_called()

    def test_missing_dependency_and_revision_abort(self):
        import gp102

        obj = self.home / "fixture"
        obj.touch()
        preflight = MagicMock()
        run = MagicMock(return_value="unexpected revision")
        with (
            patch.object(gp102, "ready", return_value=False),
            patch.object(gp102, "check_userspace"),
            patch.object(gp102, "OBJ", obj),
            patch.object(Path, "home", return_value=self.home),
            patch("shutil.which", return_value=None) as which,
            patch.object(gp102, "stage") as stage,
        ):
            with self.assertRaisesRegex(ValueError, "git and patch"):
                gp102.install([], run, preflight)
            run.assert_not_called()
            which.return_value = "fixture"
            with self.assertRaisesRegex(RuntimeError, "revision"):
                gp102.install([], run, preflight)
            stage.assert_not_called()

    def test_staging_requires_matching_kernel_and_firmware(self):
        import gp102
        import nvguard

        run = MagicMock(return_value="unrelated-kernel")
        args = (self.home, self.home / "module", self.home, run, [])
        with (
            patch.object(gp102, "BASE", self.home / "base"),
            patch.object(nvguard, "fixed"),
            patch.object(nvguard, "install") as install,
        ):
            with self.assertRaisesRegex(ValueError, "Wrong kernel"):
                gp102.stage(*args)
            run.return_value = gp102.platform.release()
            with self.assertRaisesRegex(ValueError, "parameters"):
                gp102.stage(*args)
            run.side_effect = [gp102.platform.release(), "gp10x_fan_pmu:"]
            with self.assertRaisesRegex(ValueError, "Firmware verification"):
                gp102.stage(*args)
            install.assert_not_called()

    def test_patch_result_verified_before_self_check(self):
        import nvguard

        src = self.home / "input"
        dst = self.home / "output"
        src.write_text("sample")
        original_stat = Path.stat

        def stat(path, *args, **kwargs):
            if path == self.home and sys.platform == "win32":
                return SimpleNamespace(st_mode=0o40700)
            return original_stat(path, *args, **kwargs)

        with (
            patch.object(Path, "stat", stat),
            patch.dict(nvguard.FIXES, {nvguard.sha(src): "0" * 64}),
            patch.object(releases, "system_tool", side_effect=lambda n: n),
            patch("subprocess.run") as run,
        ):

            def simulate(*args, **kwargs):
                dst.write_text("incorrect")

            run.side_effect = simulate
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                nvguard.fixed(src, dst)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][0], "patch")

    def test_preflight_resource_and_toolchain_limits(self):
        import drivers

        fake = SimpleNamespace(
            name="posix",
            geteuid=lambda: 1000,
            statvfs=lambda p: SimpleNamespace(f_favail=70000),
        )
        with (
            patch.object(drivers, "os", fake),
            patch.object(drivers.platform, "machine", return_value="x86_64"),
            patch.object(Path, "is_dir", return_value=True),
            patch.object(drivers, "run") as run,
            patch.object(drivers.shutil, "which", return_value=None) as which,
            patch.object(drivers.shutil, "disk_usage") as usage,
        ):
            with self.assertRaisesRegex(ValueError, "gcc"):
                drivers.preflight()
            which.return_value = "fixture"
            run.return_value = "wrong"
            with self.assertRaisesRegex(ValueError, "Rust"):
                drivers.preflight()
            run.return_value = "1.100.0"
            usage.return_value.free = 0
            with self.assertRaisesRegex(RuntimeError, "Insufficient"):
                drivers.preflight()
            usage.return_value.free = 8 * 1024**3
            drivers.preflight()
