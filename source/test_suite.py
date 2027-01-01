import hashlib
import io
import json
import os
import subprocess as sp
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import devices
import fleet as f
import releases as r


class Drivers(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "Linux sysfs symlink semantics")
    def test_mixed_and_missing(self):
        import drivers

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, drv in enumerate(("nvidia", "nvidia_rs", None)):
                p = root / f"pci-0{i}"
                p.mkdir()
                for k, v in (
                    ("class", "0x030000"),
                    ("vendor", "0x10de"),
                    ("device", "0x2182"),
                ):
                    (p / k).write_text(v)
                if drv:
                    (p / drv).mkdir()
                    try:
                        (p / "driver").symlink_to(p / drv, target_is_directory=True)
                    except OSError:
                        self.skipTest("symlinks unavailable")
            self.assertEqual(
                [v["Driver"] for v in drivers.bindings(root)],
                ["nvidia", "nvidia_rs", "unbound"],
            )

    def test_staged_no_change(self):
        import drivers

        with (
            patch.object(drivers, "ready", return_value=True),
            patch.object(drivers, "bindings", return_value=[]),
            patch.object(drivers.nvguard, "protected", return_value=True),
            patch.object(drivers, "run") as run,
        ):
            drivers.install()
            run.assert_not_called()

    def test_no_switch_without_guard(self):
        import drivers

        with (
            patch.object(drivers.platform, "system", return_value="Linux"),
            patch.object(drivers, "guards", return_value=[]),
            patch.object(drivers, "run") as run,
        ):
            with self.assertRaises(ValueError):
                drivers.action("driver-stock")
            run.assert_not_called()


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = patch.object(f, "HOME", Path(temp.name) / ".mining-suite")
        home.start()
        self.addCleanup(home.stop)
        self.c = dict(f.EXAMPLE, threads=1, account="test", worker="rig1")

    def test_config(self):
        with self.assertRaises(ValueError):
            f.config()
        f.configure(self.c)
        self.assertEqual(f.read("xmrig.json", {})["pools"][0]["user"], "test.rig1")
        self.assertIn("test.rig1", f.read("launch.json", {})["srb"])
        self.assertFalse(f.read("xmrig.json", {})["randomx"]["wrmsr"])

    def test_opca(self):
        old = {
            k: v
            for k, v in self.c.items()
            if k not in {"cpu_mode", "opca_address", "opca_pool"}
        }
        self.assertEqual(f.validate(old)["cpu_mode"], "xmr")
        c = dict(self.c, opca_address="Pa" + "A" * 96)
        for mode in ("opca-pool", "opca-solo"):
            profile = f.selected(c, mode)
            cpu, args = f.plan(profile, True)
            if cpu is None:
                self.fail("Missing CPU configuration")
            pool = cpu["pools"][0]
            self.assertEqual(pool["user"], c["opca_address"])
            self.assertEqual(pool["algo"], "rx/opca")
            self.assertEqual(pool["daemon"], mode == "opca-solo")
            self.assertEqual(
                pool["url"],
                "127.0.0.1:29961" if pool["daemon"] else "opca.ariabrain.com:3367",
            )
            self.assertEqual(set(args), {"opca", "srb"})
            self.assertEqual(args["srb"], f.plan(c, True)[1]["srb"])
            self.assertEqual(f.names(profile), ["opca", "srb"])
        self.assertEqual(c["cpu_mode"], "xmr")
        for changes in (
            {"opca_pool": "opca.ariabrain.com:3368"},
            {"opca_address": ""},
            {"opca_address": "Ps" + "a" * 96},
        ):
            with self.assertRaises(ValueError):
                f.selected(dict(c, **changes), "opca-solo")

    def test_retry_after_lost_response(self):
        group = object.__new__(f.syncmesh.Group)
        group.member = "primary"
        group.key = "test"

        def replay(path, payload):
            self.assertEqual(path, "txn")
            self.assertEqual(payload["failure"][0]["request_range"]["key"], group.key)
            value = payload["success"][0]["request_put"]["value"]
            return {
                "responses": [
                    {"response_range": {"kvs": [{"mod_revision": "7", "value": value}]}}
                ]
            }

        with patch.object(group, "call", side_effect=replay):
            self.assertEqual(
                group.write(None, {}),
                {"settings": {}, "revision": 7, "master": "primary"},
            )
        with (
            patch.object(group, "call", return_value={}),
            self.assertRaises(RuntimeError),
        ):
            group.write(None, {})

    def test_node_safety(self):
        node = f.nodes
        info = {
            "nettype": "mainnet",
            "height": 10,
            "target_height": 20,
            "synchronized": False,
            "outgoing_connections_count": 1,
        }
        with patch.object(node, "rpc", return_value=info) as rpc:
            with self.assertRaises(RuntimeError):
                node.require_ready({})
            with self.assertRaises(RuntimeError):
                f.action("node-stop")
            rpc.assert_called_with("get_info")
            self.assertFalse(f.action("node-start")["managed"])
            info.update(height=20, synchronized=True)
            node.require_ready({})
            info["active"] = True
            with self.assertRaises(RuntimeError):
                node.require_ready({})
            info["nettype"] = "testnet"
            self.assertFalse(node.status({})["ready"])
        with (
            patch.object(node, "rpc", side_effect=ConnectionRefusedError),
            patch.object(node, "programs", return_value={22}),
            patch.object(f.sp, "Popen") as proc,
        ):
            self.assertFalse(f.action("node-start")["ready"])
            proc.assert_not_called()

    def test_node_may_stop_own(self):
        node = f.nodes
        f.save("node.json", {"pid": 42, "since": 3, "exe": "opacrad", "sha256": "fixture"})
        for action in ("node-stop",):
            with (
                patch.object(
                    node,
                    "rpc",
                    side_effect=[
                        {"nettype": "mainnet", "start_time": 4},
                        {"active": False},
                        {"status": "OK"},
                    ],
                ) as rpc,
                patch.object(node, "programs", return_value={42}),
                patch.object(node, "owns_port", side_effect=[True, True, False]),
            ):
                f.action(action)
                self.assertEqual(rpc.call_args.args, ("stop_daemon",))
                self.assertNotIn("pid", f.read("node.json", {}))

    def test_kernel(self):
        _, args = f.plan(dict(self.c, quantus_kernel=2))
        self.assertEqual(args["srb"][-2:], ["--gpu-kernel", "2"])
        self.assertNotIn("--gpu-kernel", f.plan(self.c)[1]["srb"])
        with self.assertRaises(ValueError):
            f.plan(dict(self.c, quantus_kernel=2, algorithm="z0"))

    def test_input(self):
        for change in (
            {"threads": 0},
            {"gpu_pool": "invalid"},
            {"gpu_login": "--other"},
            {"threads": True},
            {"cpu": False, "gpu": "off"},
            {"unknown": False},
        ):
            with self.assertRaises(ValueError):
                f.validate(dict(self.c, **change))

    def test_adapters(self):
        for name in ("srb", "onezero", "lol"):
            x, args = f.plan(
                dict(
                    self.c,
                    gpu=name,
                    cpu=False,
                    gpu_pool="pool.example:9999",
                    gpu_login="other",
                )
            )
            self.assertIsNone(x)
            self.assertIn("other", args[name])
            self.assertIn("pool.example:9999", " ".join(args[name]))

    def test_pause_across_boot(self):
        f.stop(True)
        self.assertTrue(f.paused(f.read("control.json"), "new"))
        f.stop(False)
        self.assertTrue(f.paused(f.read("control.json"), "new"))
        self.assertFalse(f.paused({"pause": "old"}, "new"))
        self.assertTrue(f.paused({"pause": "old"}, "old"))
        with (
            patch.object(f, "autopath", return_value=f.HOME / "control.json"),
            patch.object(f, "boot_identity", return_value="new"),
        ):
            self.assertEqual(f.start(), {"skipped": True})

    def test_boot_id(self):
        # Test the Linux read path using a synthetic id. The Windows NT API
        # return buffer and short-output case are exercised in test_connections.
        from types import SimpleNamespace

        import platform_win

        with (
            patch.object(platform_win, "os", SimpleNamespace(name="posix")),
            patch.object(Path, "read_text", return_value="boot-fixture\n"),
        ):
            self.assertEqual(f.boot_identity(), "boot-fixture")
            self.assertEqual(f.boot_identity(), f.boot_identity())

    def test_lock(self):
        with f.lock("runner"), self.assertRaises(RuntimeError):
            f.configure(self.c)

    def test_apply(self):
        f.configure(self.c)
        f.save("bench.json", {"best": 1, "config": f.fingerprint(f.config())})
        f.apply_best()
        self.assertEqual(f.read("xmrig.json", {})["cpu"]["rx"], [-1])
        f.configure(dict(self.c, account="other"))
        with self.assertRaises(ValueError):
            f.apply_best()

    def test_rate(self):
        self.assertEqual(f.rates("speed 10s/60s/15m 1205.0 n/a n/a H/s"), 1205)
        self.assertEqual(f.rates("Total: 120.75 MH/s"), 120750000)
        self.assertEqual(f.rates("Hashrate     103.00 MH/s"), 103000000)
        self.assertIsNone(f.rates("rejected 0"))

    def test_ssh(self):
        for addr in ("-Fbad", "x;bad", "user@host cmd", "a@b@c", "@bad"):
            with self.assertRaises(ValueError):
                devices.target(addr, "Linux")
        with patch.object(devices, "invoke", return_value="rig") as invoke:
            dev = devices.target("user@machine", "Linux")
            devices.register(dev)
            self.assertIn("StrictHostKeyChecking=yes", invoke.call_args.args[0])
            with self.assertRaises(ValueError):
                devices.remote(dev["host"], "anything")
            self.assertEqual(invoke.call_count, 1)

    def test_install_manifest(self):
        with patch.object(devices, "invoke", side_effect=["posix 1", "", "", "{}"]) as invoke:
            f.save("devices.json", {"lab": devices.target("lab", "Linux")})
            devices.remote("lab", "install")
            sent = invoke.call_args_list[2].args[0]
            self.assertIn("scp", sent)
            self.assertFalse(
                any(Path(i).name in ("config.json", "devices.json", "ssh.conf") for i in sent)
            )
            self.assertTrue(all((f.ROOT / x).is_file() for x in devices.PACKAGE))

    def test_updater(self):
        from test_safety import fixture

        payload = (
            fixture() if r.WIN else b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00" + bytes(44)
        )
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("dir/" + r.binary("xmrig"), payload)
            z.writestr("../unwanted", b"ignored")
        raw = b.getvalue()
        asset = {
            "name": "fixture.zip",
            "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
            "browser_download_url": "test",
        }
        folder = f.HOME / "bin"
        with (
            patch.object(r, "latest", return_value=("1", asset)),
            patch.object(r, "fetch", side_effect=lambda _: io.BytesIO(raw)),
        ):
            r.refresh(folder, ["xmrig"], True)
            self.assertEqual((folder / r.binary("xmrig")).read_bytes(), payload)
            self.assertFalse((folder / "unwanted").exists())
            asset["digest"] = "sha256:" + "0" * 64
            with self.assertRaises(ValueError):
                r.refresh(folder, ["xmrig"], True)
            self.assertEqual((folder / r.binary("xmrig")).read_bytes(), payload)


def smoke_cli(run, cmd):
    if (
        cmd not in ("status", "boot", "disable")
        or not run
        or not Path(run[0]).is_absolute()
        or run != f.RUN
    ):
        raise ValueError("Unexpected smoke-test command")
    return [*run, cmd]


def checked_launcher(root, name):
    allowed = {
        "Check updates",
        "Install or update miners",
        "Start",
        "Status",
        "Pause until reboot",
        "Light",
        "Stop until resumed",
        "Enable autostart",
        "Disable autostart",
    }
    if name not in allowed or any(c in str(root) for c in '%!^&|<>()"\r\n'):
        raise ValueError("Unsafe smoke-test launcher")
    path = root / "launch" / (name + ".cmd")
    r.reject_links(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


@unittest.skipUnless(
    os.environ.get("FLEET_SMOKE") == "1" and f.WIN, "optional Windows loopback test"
)
class WindowsLinks(unittest.TestCase):
    def test_cmd(self):
        f.verify(["xmrig", "srb"])
        with tempfile.TemporaryDirectory(dir=f.HOME) as temp:
            home = Path(temp) / ".mining-suite"
            (home / "bin").mkdir(parents=True)
            for name in ("xmrig.exe", "SRBMiner-MULTI.exe", "versions.json"):
                os.link(f.HOME / "bin" / name, home / "bin" / name)
            env = dict(r.clean_environment(), USERPROFILE=temp, HOME=temp, APPDATA=temp)
            env["PATH"] = str(Path(f.sys.executable).parent) + os.pathsep + env["PATH"]
            env["NoDefaultCurrentDirectoryInExePath"] = "1"
            for key in ("xmrig", "srb"):
                proof = r.receipt(f.HOME / "bin", key)
                (home / proof.name).write_bytes(proof.read_bytes())

            def call(name, ok=True):
                launcher = checked_launcher(f.ROOT, name)
                cmd = [
                    str(Path(r.system_tool("tasklist.exe")).with_name("cmd.exe")),
                    "/d",
                    "/c",
                    "call",
                    str(launcher),
                ]
                p = sp.run(
                    cmd,
                    check=False,
                    cwd=temp,
                    input=b"x\r\n",
                    env=env,
                    capture_output=True,
                    timeout=40,
                )
                self.assertEqual(p.returncode == 0, ok, (name, p.stdout, p.stderr))
                return p.stdout

            def cli(cmd):
                return json.loads(
                    sp.check_output(smoke_cli(f.RUN, cmd), env=env, cwd=temp, timeout=20)
                )

            c = f.validate(
                dict(
                    f.EXAMPLE,
                    cpu_pool="127.0.0.1:59998",
                    gpu_pool="127.0.0.1:59999",
                    account="offline",
                    threads=1,
                )
            )
            (home / "config.json").write_text(json.dumps(c))
            try:
                call("Check updates")
                call("Install or update miners")
                call("Start")
                time.sleep(3)
                call("Status")
                self.assertEqual(
                    set(cli("status")["active"]),
                    {"xmrig", "srb"},
                    (home / "runner.log").read_text(errors="replace")[-700:],
                )
                call("Start", False)
                call("Pause until reboot")
                self.assertEqual(cli("status")["pause"], "boot")
                call("Light")
                time.sleep(2)
                call("Stop until resumed")
                call("Enable autostart")
                self.assertTrue(cli("boot")["skipped"])
                call("Disable autostart")
                self.assertEqual(cli("status")["pause"], "manual")
                self.assertFalse(cli("status")["active"])
            finally:
                cli("disable")
                time.sleep(1)


if __name__ == "__main__":
    unittest.main()
