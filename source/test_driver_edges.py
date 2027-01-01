"""Simulated driver packaging and policy checks in a private directory."""

import hashlib
import io
import os
import platform
import tarfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import drivers as d
import gp102 as g
import nvguard as n
import releases
from test_workflows import Isolated, mapping


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Drivers(Isolated):
    def setUp(self):
        super().setUp()
        for mod, name, path in [
            (d, "BASE", "base"),
            (g, "BASE", "pascal"),
            (d, "MARKER", "marker"),
            (g, "OBJ", "obj"),
            (g, "GSP", "gsp"),
        ]:
            self.enterContext(patch.object(mod, name, self.home / path))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(platform, "system", return_value="Linux"))
        self.rows = self.enterContext(patch.object(d, "bindings", return_value=[]))
        self.invoke = MagicMock(return_value=g.VERSION)

    def test_staging_contract(self):
        src = self.home / "verified"
        src.write_bytes(b"test")
        dest = d.BASE / "driver"
        tmp = dest.with_name(".driver." + "a" * 32 + ".new")

        def check(*args):
            d.validate_privileged(["sudo", "-n", *map(str, args)])

        with self.assertRaises(ValueError):
            d.validate_privileged(["sudo"])
        check("unlink", d.MARKER)
        with patch.object(n, "BOUNDED", n.sha(src)):
            check("/usr/sbin/logrotate", "--debug", src)
        with self.assertRaisesRegex(ValueError, "target"):
            check("install", "-D", "-m", "0644", src, dest)
        with self.assertRaisesRegex(ValueError, "source"):
            check("mv", "-fT", src, dest)
        with self.assertRaisesRegex(ValueError, "destination"):
            check("install", "-D", "-m", "0644", src, self.home / tmp.name)
        d.BASE.mkdir()
        with (
            patch.object(Path, "stat", return_value=MagicMock(st_uid=1000, st_mode=0o777)),
            patch.object(releases, "reject_links"),
            patch.object(releases, "trusted_root"),
            self.assertRaises(PermissionError),
        ):
            check("mv", "-fT", tmp, dest)
        with (
            patch.object(Path, "exists", return_value=False),
            patch.object(releases, "trusted_root") as trust,
        ):
            check("mv", "-fT", tmp, dest)
            trust.assert_called_once_with(tmp)

    @unittest.skipUnless(
        os.name == "posix", "Requires POSIX modes, symbolic links or Linux file layout"
    )
    def test_tools(self):
        rust = self.home / ".cargo/bin/rustup"
        rust.parent.mkdir(parents=True)
        rust.touch()
        for p in [rust, rust.parent, rust.parent.parent]:
            p.chmod(0o700)
        with (
            patch.object(releases, "system_tool", side_effect=str),
            patch.object(d.sp, "run") as run,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = " ok "
            self.assertEqual(d.run("sudo", "-n", "true"), "ok")
            self.assertEqual(run.call_args.args[0], ["sudo", "-n", "true"])
            with self.assertRaises(ValueError):
                d.run("nice", "make")
            d.run("nice", "-n", "12", "make")
            d.run("rustup", "show")
            self.assertEqual(run.call_args.args[0][0], str(rust))
            rust.chmod(0o722)
            with self.assertRaises(PermissionError):
                d.run("rustup", "show")

    def test_requirements(self):
        with (
            patch.object(d, "os") as os_,
            patch.object(platform, "machine", return_value="x86_64"),
            patch.object(Path, "is_dir") as headers,
            patch.object(d.shutil, "which") as which,
            patch.object(d, "run", self.invoke),
            patch.object(d.shutil, "disk_usage") as space,
        ):
            with self.assertRaisesRegex(ValueError, "regular"):
                d.preflight()
            os_.name = "posix"
            os_.geteuid.return_value = 1000
            headers.return_value = False
            with self.assertRaisesRegex(ValueError, "headers"):
                d.preflight()
            headers.return_value = True
            which.return_value = None
            with self.assertRaisesRegex(ValueError, "gcc"):
                d.preflight()
            which.side_effect = lambda tool: tool != "patch"
            with self.assertRaisesRegex(ValueError, "Rust"):
                d.preflight()
            self.invoke.return_value = "1.100.0-x64"
            space.return_value.free = 0
            with self.assertRaises(RuntimeError):
                d.preflight()
            space.return_value.free = 9 * 1024**3
            os_.statvfs.return_value.f_favail = 90000
            with self.assertRaisesRegex(ValueError, "patch"):
                d.preflight()
            which.side_effect = str
            d.preflight()
            self.invoke.assert_called_with("sudo", "-n", "true")

    def test_dispatch(self):
        with (
            patch.object(d, "run", self.invoke),
            patch.object(d, "read", return_value=""),
            patch.object(d, "guards") as guard,
            patch.object(platform, "system") as platform_name,
        ):
            platform_name.return_value = "Other"
            for cmd in ["driver-status", "driver-stock"]:
                with self.assertRaises(ValueError):
                    d.action(cmd)
            platform_name.return_value = "Windows"
            with patch.object(d.shutil, "which", return_value=True):
                self.assertEqual(mapping(d.action("driver-status"))["NVIDIA"], [g.VERSION])
            platform_name.return_value = "Linux"
            self.rows.return_value = [{"GPU": "GTX 1080 Ti"}]
            self.assertIn("GP102", str(d.status()["Profile"]))
            with (
                patch.object(g, "install", return_value="test"),
                patch.object(n, "log_guard", return_value="ok"),
            ):
                self.assertEqual(mapping(d.action("driver-install"))["Installation"], "test")
            with self.assertRaises(ValueError):
                d.action("other")
            guard.return_value = []
            with self.assertRaises(ValueError):
                d.action("driver-stock")
            guard.return_value = ["guard"]
            for _ in range(2):
                self.assertEqual(mapping(d.action("driver-stock"))["On next boot"], "NVIDIA")
                d.MARKER.touch()
            self.assertEqual(sum(c.args[0] == "sudo" for c in self.invoke.call_args_list), 1)

    def test_install_revision(self):
        target = d.BASE / "tools" / g.LAUNCH
        target.parent.mkdir(parents=True)
        with (
            patch.object(d, "ready", return_value=True),
            patch.object(n, "upgrade_legacy") as upgrade,
        ):
            self.assertIn("No changes", str(d.install()))
            with patch.object(platform, "system", return_value="Windows"):
                self.assertIn("No changes", str(d.install()))
            target.write_bytes(b"old")
            with self.assertRaisesRegex(ValueError, "Unknown launcher"):
                d.install()
            with patch.object(n, "protected", side_effect=[False, True]):
                self.assertIn("updated", str(d.install()))
            self.assertEqual(upgrade.call_count, 2)

    def test_tar_and_verification(self):
        def archive(link=False):
            data = io.BytesIO()
            with tarfile.open(mode="w:gz", fileobj=data) as tf:
                item = tarfile.TarInfo("nvdriver-" + d.COMMIT + "/kernel-open/nvidia_rs.ko")
                if link:
                    item.type = tarfile.SYMTYPE
                tf.addfile(item)
            return data.getvalue()

        content = archive()
        target = d.BASE / "tools" / g.LAUNCH
        target.parent.mkdir(parents=True)
        target.write_bytes(b"old")
        with (
            patch.object(d, "ready", return_value=False) as ready,
            patch.object(d, "preflight"),
            patch.object(d, "run", self.invoke),
            patch.object(releases, "fetch", side_effect=lambda *a, **k: io.BytesIO(content)),
            patch.object(n, "fixed", return_value=target),
            patch.object(n, "install") as install,
        ):
            with (
                patch.object(releases, "LIMIT", 1),
                self.assertRaisesRegex(ValueError, "large"),
            ):
                d.install()
            with self.assertRaisesRegex(ValueError, "mismatch"):
                d.install()
            with (
                patch.object(d, "DIGEST", digest(content)),
                patch.object(d, "tarfile", spec=["open"]),
                self.assertRaisesRegex(ValueError, "safe TAR"),
            ):
                d.install()
            content = archive(True)
            with (
                patch.object(d, "DIGEST", digest(content)),
                self.assertRaisesRegex(ValueError, "Unsafe"),
            ):
                d.install()
            content = archive()
            with (
                patch.object(d, "DIGEST", digest(content)),
                patch.dict(n.FIXES, {n.sha(target): "next"}),
            ):
                with self.assertRaisesRegex(ValueError, "kernel"):
                    d.install()
                self.invoke.return_value = platform.release()
                d.module().parent.mkdir(parents=True)
                d.module().write_bytes(b"other")
                with self.assertRaisesRegex(ValueError, "Installation mismatch"):
                    d.install()
                install.assert_not_called()
                d.module().write_bytes(b"")
                with self.assertRaisesRegex(RuntimeError, "verification"):
                    d.install()
                ready.side_effect = [False, True]
                self.assertIn("Binding", str(d.install()))
                self.assertEqual(install.call_count, 6)

    @unittest.skipUnless(
        os.name == "posix", "Requires POSIX modes, symbolic links or Linux file layout"
    )
    def test_firmware(self):
        rows = [dict(GPU="GTX 1660 Ti")]
        with self.assertRaisesRegex(ValueError, "differ"):
            g.check_userspace(rows, MagicMock(side_effect=[g.VERSION, "old"]))
        with self.assertRaisesRegex(ValueError, "gsp"):
            g.check_userspace(rows, self.invoke)
        g.GSP.touch()
        with patch.object(
            n,
            "sha",
            return_value="369602eb3c63a398c0532052317938389a3d29e0f5660179dd15b47cda177df2",
        ):
            g.check_userspace(rows, self.invoke)
        (self.home / "link").symlink_to(g.GSP)
        with self.assertRaisesRegex(ValueError, "symlink"):
            g.firmware_hash(self.home)
        g.OBJ.touch()
        with patch.object(
            n,
            "sha",
            return_value="5269a23ffba19a17fe16f076463e7ad4151254659441d1711bee6c6221ff6f4b",
        ):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                g.extract(self.home, self.home / "bad", g.OBJ, self.invoke)
            with patch.object(g, "HASH106", digest(b"")):
                g.extract(self.home, self.home / "fw", g.OBJ, self.invoke, "gp106")
            self.assertIn("gp106", self.invoke.call_args.args)
        with (
            patch.object(n, "fixed", return_value=g.OBJ),
            patch.object(g, "FW_HASH", digest(b"")),
            patch.object(n, "install") as copy,
        ):
            self.invoke.side_effect = [platform.release(), "gp10x_fan_pmu:"] * 2
            with self.assertRaises(RuntimeError):
                g.stage(self.home, g.OBJ, self.home, self.invoke, [])
            with patch.object(g, "ready", return_value=True):
                g.stage(self.home, g.OBJ, self.home, self.invoke, [])
            self.assertEqual(copy.call_count, 8)

    def test_pascal_flow(self):
        with (
            patch.object(g, "ready", return_value=True) as ready,
            patch.object(g.shutil, "which") as which,
            patch.object(g, "extract") as extract,
            patch.object(g, "stage") as stage,
        ):
            self.assertIn("already", g.install([], self.invoke, MagicMock()))
            ready.return_value = False
            with self.assertRaisesRegex(ValueError, "source"):
                g.install([], self.invoke, MagicMock())
            g.OBJ.touch()
            which.return_value = None
            with self.assertRaisesRegex(ValueError, "git"):
                g.install([], self.invoke, MagicMock())
            which.return_value = "tool"
            with self.assertRaisesRegex(RuntimeError, "revision"):
                g.install([], self.invoke, MagicMock())
            stage.assert_not_called()
            self.invoke.side_effect = lambda name, *a, **k: (
                g.VERSION if name != "git" else g.REV
            )
            self.assertIn("Activate", g.install([], self.invoke, MagicMock()))
            self.assertEqual(extract.call_args.args[-1], "gp102")
            stage.assert_called_once()

    def redirected(self, path):
        p = Path(path)
        if str(p).startswith(
            ("/var/lib/mining-suite/", "/etc/", "/run/systemd/", "/usr/sbin/")
        ):
            return self.home / p.relative_to("/")
        return p

    def copy(self, src, dest, run, mode="0644"):
        self.assertTrue(dest.is_relative_to(self.home))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())

    @unittest.skipUnless(
        os.name == "posix", "Requires POSIX modes, symbolic links or Linux file layout"
    )
    def test_launcher_repair(self):
        target = self.home / "launcher"
        wrapper = self.home / "managed-run"
        target.write_bytes(b"old")
        wrapper.write_bytes(b"legacy")

        def tool(args, **kwargs):
            if "-o" in args:
                args[args.index("-o") + 1].write_bytes(b"fixed")

        with (
            patch.object(n, "Path", side_effect=self.redirected),
            patch.object(n, "install", side_effect=self.copy),
            patch.dict(n.FIXES, {n.sha(target): digest(b"fixed")}),
            patch.object(n, "LEGACY", n.sha(wrapper)),
            patch.object(releases, "system_tool", side_effect=str),
            patch.object(n.sp, "run", side_effect=tool),
        ):
            with (
                patch.dict(n.FIXES, {n.sha(target): "wrong"}),
                self.assertRaisesRegex(ValueError, "checksum"),
            ):
                n.repair(target, self.invoke)
            n.upgrade_legacy(target, self.invoke)
            self.assertEqual(target.read_bytes(), b"fixed")
            self.assertIn("python3 -I", wrapper.read_text())
            self.assertFalse(n.repair(target, self.invoke))
            n.upgrade_legacy(target, self.invoke)
            backup = self.redirected("/var/lib/mining-suite/rollback") / (
                "launcher-" + n.sha(target)[:12]
            )
            backup.write_bytes(b"wrong")
            with self.assertRaisesRegex(RuntimeError, "Backup"):
                n.backup(target, self.invoke)
        with (
            patch.object(releases, "reject_links"),
            patch.object(Path, "is_symlink", return_value=True),
            self.assertRaisesRegex(ValueError, "symlink"),
        ):
            n.install(target, wrapper, self.invoke)

    @unittest.skipUnless(
        os.name == "posix", "Requires POSIX modes, symbolic links or Linux file layout"
    )
    def test_log_policy(self):
        rules = self.redirected("/etc/logrotate.d/rsyslog")
        with (
            patch.object(n, "Path", side_effect=self.redirected),
            patch.object(n, "install", side_effect=self.copy),
            patch.object(n.shutil, "disk_usage") as space,
        ):
            self.assertEqual(n.log_guard(self.invoke), "not applicable")
            self.redirected("/run/systemd/system").mkdir(parents=True)
            for path in [rules, self.redirected("/usr/sbin/logrotate")]:
                path.parent.mkdir(parents=True)
                path.touch()
            rules.write_text("log {\n\tweekly\n}")
            self.assertIn("custom", n.log_guard(self.invoke))
            self.invoke.return_value = "/var/log tmpfs"
            space.return_value.total = 500000
            with patch.object(n, "DEFAULT", n.sha(rules)):
                with self.assertRaisesRegex(ValueError, "Unknown log"):
                    n.log_guard(self.invoke)
                with patch.object(
                    n, "BOUNDED", digest(n.bounded_rules(rules.read_text()).encode())
                ):
                    for _ in range(2):
                        self.assertIn("6 MiB", n.log_guard(self.invoke))
                        self.assertIn("maxsize 6M", rules.read_text())
                    self.redirected(
                        "/etc/systemd/system/mining-suite-logrotate.timer"
                    ).write_text("custom")
                    with self.assertRaisesRegex(ValueError, "Custom timer"):
                        n.log_guard(self.invoke)
