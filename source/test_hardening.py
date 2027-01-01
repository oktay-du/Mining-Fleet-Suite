"""Offline regression tests for release boundaries."""

import io
import json
import os
import ssl
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import devices
import drivers
import fleet
import gp102_session
import releases
import suite_link
import syncmesh


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(fleet, "HOME", self.home))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))

    def test_alias_directives(self):
        config = self.home / "ssh.conf"
        for directive in [
            "Match exec whoami",
            "ProxyCommand x",
            "Include other",
            "LocalCommand x",
            "RemoteCommand x",
            "PKCS11Provider x",
        ]:
            config.write_text("Host lab\n " + directive)
            with self.assertRaises(ValueError):
                devices.options()
        config.write_text("Host lab\n HostName rig\n User demo\n Port 22\n")
        self.assertIn(str(config), devices.options())
        if os.name == "posix":
            config.chmod(0o620)
            with self.assertRaises(PermissionError):
                devices.options()

    def test_misbound_scp(self):
        fleet.save("devices.json", {"-bad": devices.target("lab", "Linux")})
        with self.assertRaises(ValueError):
            devices.remote("-bad", "install")

    def test_tools(self):
        for cmd in [
            ("sh", "-c", "x"),
            ("sudo", "-n", "sh"),
            ("nice", "-n", "12", "sh"),
            ("./git",),
        ]:
            with self.assertRaises(ValueError):
                drivers.run(*cmd)
        with self.assertRaises(RuntimeError):
            gp102_session.active("--help")

    @unittest.skipUnless(os.name == "posix", "POSIX ownership")
    def test_executable_trust(self):
        helper = self.home / "tool"
        helper.touch(mode=0o700)
        with self.assertRaises(PermissionError):
            releases.trusted_root(helper)

    @unittest.skipUnless(os.name == "posix", "POSIX link creation")
    def test_linked_bin(self):
        (self.home / "bin").symlink_to(self.home)
        with self.assertRaises(ValueError):
            fleet.verify(["xmrig"])
        with self.assertRaises(ValueError):
            releases.refresh(self.home / "bin", [])

    def test_linked_or_traversing_member(self):
        for name in ("../app", "/app", "d/app"):
            archive = self.home / "file.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                entry = zipfile.ZipInfo(name)
                if name == "d/app":
                    entry.external_attr = 0o120777 << 16
                bundle.writestr(entry, b"invalid")
            with self.assertRaises(ValueError):
                releases.unpack(archive, self.home / "app")
            self.assertFalse((self.home / "app").exists())

    def test_redirect_controls(self):
        for url in (
            "https://github.com/\rtest",
            "https://github.com/\\test",
            "https://github.com:443/x",
        ):
            with self.assertRaises(ValueError):
                releases.fetch(url)

    def test_asset_path(self):
        name = "xmrig-1.2.3-" + (
            "windows-x64.zip" if releases.WIN else "linux-static-x64.tar.gz"
        )
        asset = dict(
            name=name,
            size=1,
            digest="sha256:" + "0" * 64,
            browser_download_url="https://github.com/xmrig/xmrig/releases/download/../other/"
            + name,
        )
        data = dict(assets=[asset], draft=False, prerelease=False, tag_name="v1")
        with (
            patch.object(releases, "fetch", return_value=io.BytesIO(json.dumps(data).encode())),
            self.assertRaisesRegex(ValueError, "download URL"),
        ):
            releases.latest("xmrig")

    def test_mcp_recovers(self):
        lines = " " * (1024 * 1024) + "0" + '\n{"jsonrpc":"2.0","method":"ping","id":3}\n'
        with patch("sys.stdin", io.StringIO(lines)), patch("sys.stdout", io.StringIO()) as out:
            suite_link.main(["mcp"])
            a, b = map(json.loads, out.getvalue().splitlines())
            self.assertEqual(a["error"]["code"], -32700)
            self.assertEqual(b["result"], {})

    @unittest.skipUnless(os.name == "posix", "systemd")
    def test_autostart(self):
        service = self.home / "app.service"
        with (
            patch.object(fleet, "autopath", return_value=service),
            patch.object(fleet, "config"),
            patch("subprocess.run") as run,
            patch.object(fleet, "RUN", ["/demo ü/MiningFleet"]),
        ):
            fleet.autostart(True)
            self.assertIn("boot", service.read_text())
            fleet.autostart(False)
            self.assertFalse(service.exists())
            self.assertEqual(
                [c.args[0][2] for c in run.call_args_list],
                ["daemon-reload", "enable", "disable"],
            )
            with patch.object(fleet, "RUN", ["/demo\nnew"]), self.assertRaises(ValueError):
                fleet.autostart(True)

    def test_tls(self):
        context = ssl.create_default_context()
        with (
            patch.object(
                syncmesh.ssl, "create_default_context", return_value=context
            ) as create,
            patch.object(ssl.SSLContext, "load_cert_chain"),
        ):
            group = syncmesh.Group(
                self.home, dict(member="lab", group="demo", endpoints=["127.0.0.1"])
            )
            create.assert_called_once_with(cafile=str(self.home / "server-ca.pem"))
            self.assertTrue(group.tls.check_hostname)
            self.assertEqual(group.tls.verify_mode, ssl.CERT_REQUIRED)
            with patch("http.client.HTTPSConnection") as connect:
                connect.return_value.getresponse.return_value.status = 200
                connect.return_value.getresponse.return_value.read.return_value = (
                    b'{"header":{"revision":"1"}}'
                )
                group.call("range", {})
                self.assertIs(connect.call_args.kwargs["context"], context)

    def test_pool_placeholder(self):
        for mode in ("xmr", "opca-solo", "opca-pool"):
            config = dict(
                fleet.EXAMPLE,
                worker="demo",
                account="offline",
                cpu=True,
                cpu_mode=mode,
                opca_address="Pa" + "A" * 96,
            )
            plan, _ = fleet.plan(config)
            if plan is None:
                self.fail("CPU plan missing")
            self.assertEqual(plan["pools"][0]["pass"], "x")

    def test_profiles_and_control(self):
        from unittest.mock import Mock

        def simulate(command, **kwargs):
            self.assertEqual(command[:-1], fleet.RUN + ["run"])
            self.assertFalse(kwargs.get("shell", False))
            fleet.save("live.json", dict(id=command[-1], active=["synthetic"]))
            return Mock(poll=lambda: None)

        with (
            patch.object(fleet, "check_external"),
            patch.object(fleet, "status", return_value={}),
            patch.object(fleet, "boot_identity", return_value="boot-A"),
            patch("subprocess.Popen", side_effect=simulate) as launch,
        ):
            for cpu, gpu in [
                (True, "off"),
                (False, "srb"),
                (True, "srb"),
                (False, "onezero"),
                (False, "lol"),
            ]:
                config = dict(
                    fleet.EXAMPLE, worker="demo", threads=1, account="offline", cpu=cpu, gpu=gpu
                )
                fleet.save("config.json", config)
                xmr, args = fleet.plan(config)
                self.assertEqual(xmr is not None, cpu)
                self.assertEqual(set(args), set(fleet.names(config)))
                folder = self.home / "bin"
                folder.mkdir(exist_ok=True)
                versions = {}
                for key in args:
                    f = folder / releases.binary(key)
                    f.write_bytes(b"synthetic")
                    versions[key] = dict(sha256=releases.digest(f))
                    releases.receipt(folder, key).write_text(releases.digest(f))
                fleet.save("bin/versions.json", versions)
                fleet.start("light")
                self.assertEqual(fleet.read("control.json", {})["profile"], "light")
                fleet.stop(False)
                self.assertEqual(fleet.read("control.json", {})["pause"], "boot-A")
                fleet.start("normal")
                fleet.stop(True)
                self.assertEqual(fleet.read("control.json", {})["pause"], "manual")
            self.assertEqual(launch.call_count, 10)

    def test_replaced_binary_and_manifest(self):
        directory = self.home / "bin"
        directory.mkdir()
        exe = directory / releases.binary("xmrig")
        exe.write_bytes(b"first")
        proof = releases.receipt(directory, "xmrig")
        proof.write_text(releases.digest(exe))
        fleet.save("bin/versions.json", {"xmrig": {"sha256": releases.digest(exe)}})
        fleet.verify(["xmrig"])
        exe.write_bytes(b"second")
        fleet.save("bin/versions.json", {"xmrig": {"sha256": releases.digest(exe)}})
        with self.assertRaises(RuntimeError):
            fleet.verify(["xmrig"])

    def test_changed_node_and_config(self):
        import nodes

        exe = self.home / nodes.EXE
        exe.write_bytes(b"first")
        exe.chmod(0o700)
        nodes.register(exe, fleet.read, fleet.save)
        exe.write_bytes(b"second")
        fleet.save("node.json", dict(exe=str(exe), sha256=releases.digest(exe)))
        with (
            patch.object(nodes, "status", return_value=dict(state="offline", online=False)),
            patch.object(nodes, "programs", return_value=set()),
            self.assertRaises(ValueError),
        ):
            nodes.control("node-start", fleet.read, fleet.save)

    def test_child_environment(self):
        with patch.dict(
            os.environ,
            LD_PRELOAD="bad",
            PYTHONHOME="bad",
            GIT_EXEC_PATH="bad",
            SYSTEMD_BUS_ADDRESS="bad",
            PSModulePath="bad",
            PATH="bad",
        ):
            env = releases.clean_environment()
        self.assertNotIn("bad", env.values())

    def test_ssh_prefix_and_destination(self):
        options = devices.options()
        self.assertEqual(options[-2:], ["-F", "none"])
        for args in [
            ["ssh", "-F", "other", "host", "hostname"],
            ["ssh", *options, "-oBad", "hostname"],
            ["scp", *options, "secret", "host:other"],
            ["ssh", *options, "lab", "hostname\nanything"],
        ]:
            with self.assertRaises(ValueError):
                devices.invoke(args)

    def test_privileged_arguments(self):
        for args in [
            ["systemctl", "enable", "unrelated"],
            ["/usr/bin/python3", "-I", "-c", "print(1)"],
            ["unlink", "/other"],
            ["shutdown", "-r", "now"],
            ["mv", "-fT", str(self.home / "invalid"), "/other"],
            ["/usr/bin/python3", "-I", "-c", drivers.LEGACY_TEMP, "70", "80"],
        ]:
            with self.assertRaises(ValueError):
                drivers.validate_privileged(["sudo", "-n", *args])
        drivers.validate_privileged(
            ["sudo", "-n", "/usr/bin/python3", "-I", "-c", drivers.LEGACY_TEMP, "78", "70"]
        )

    def test_runner_and_recovery(self):
        for ids in [(0, 100, [100]), (10, 0, []), (10, 10, [0])]:
            with self.assertRaises(RuntimeError):
                gp102_session.runner_groups(*ids)
        self.assertEqual(gp102_session.runner_groups(10, 10, [10]), [10])
        with self.assertRaises(RuntimeError):
            gp102_session.recovery_commands(["other"], {})
        with self.assertRaises(RuntimeError):
            gp102_session.recovery_commands([], {"0000:00:01.0": "--help"})
        self.assertIn(
            ("/usr/sbin/modprobe", "nvidia"), gp102_session.recovery_commands(["nvidia"], {})
        )

    def test_module_source(self):
        (self.home / "SOURCE").write_text("old\ninvalid\n")
        (self.home / "nvidia_rs.ko").write_bytes(b"synthetic")
        with self.assertRaisesRegex(RuntimeError, "revision"):
            gp102_session.verify_installation(self.home)

    def test_shortcut_environment(self):
        import matrix_updater as up

        root = self.home / "Test ü" / up.NAME
        root.mkdir(parents=True)
        (root / up.EXE).touch()
        with patch.dict(os.environ, PSModulePath="bad", PATH="bad"):
            env = up.shortcut_env(self.home, root, "Programs")
            self.assertEqual(env["FLEET_EXE"], str(root / up.EXE))
            self.assertNotIn("bad", env.values())
        with self.assertRaises(ValueError):
            up.shortcut_env(self.home, root, "Other")

    def test_smoke_commands(self):
        import test_suite

        with self.assertRaises(ValueError):
            test_suite.checked_launcher(fleet.ROOT, "../Status")
        with self.assertRaises(ValueError):
            test_suite.checked_launcher(self.home / "%var%", "Status")
        with self.assertRaises(ValueError):
            test_suite.smoke_cli(fleet.RUN, "update")
        self.assertEqual(test_suite.smoke_cli(fleet.RUN, "status")[-1], "status")

    @unittest.skipUnless(os.name == "posix", "POSIX staging")
    def test_patch_destination(self):
        import nvguard

        launcher = self.home / "launcher"
        launcher.touch()
        out = self.home / "existing"
        out.touch()
        with (
            patch.dict(nvguard.FIXES, {nvguard.sha(launcher): "expected"}),
            self.assertRaises(PermissionError),
        ):
            nvguard.fixed(launcher, out)

    @unittest.skipUnless(os.name == "posix", "systemd")
    def test_legacy_restore(self):
        fleet.save("legacy.json", {"managed": True})
        with (
            patch.object(fleet, "synchronize"),
            patch.object(fleet, "config", return_value={}),
            patch.object(fleet, "selected", return_value={"gpu": "off"}),
            patch.object(fleet, "verify"),
            patch.object(fleet, "start", side_effect=RuntimeError("fixture")),
            patch.object(releases, "system_tool", side_effect=lambda name: "/usr/bin/" + name),
            patch("subprocess.run") as run,
        ):
            run.return_value.returncode = 0
            with self.assertRaisesRegex(RuntimeError, "fixture"):
                fleet.switch_legacy_cpu("opca-pool")
            self.assertEqual(
                [c.args[0][-2:] for c in run.call_args_list[1:]],
                [["stop", "mining-cpu"], ["start", "mining-cpu"]],
            )
            for call in run.call_args_list:
                self.assertNotIn("LD_PRELOAD", call.kwargs["env"])

    def test_profile_helper_rejected_before_state_change(self):
        import console

        fleet.save("legacy.json", {"managed": True})
        with (
            patch("builtins.input", return_value="YES"),
            patch.object(releases, "trusted_root", side_effect=PermissionError),
            patch.object(fleet, "action") as action,
            self.assertRaises((PermissionError, ValueError)),
        ):
            console.execute("normal")
        action.assert_not_called()
