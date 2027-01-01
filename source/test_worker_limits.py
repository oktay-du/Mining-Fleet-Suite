"""Additional worker shutdown and measurement regressions."""

import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fleet
import releases
from test_workflows import Isolated


class WorkerLimits(Isolated):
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

    def test_rejected_after_short_benchmark(self):
        for counts, duration in [([], 35), ([1], 301)]:
            with self.assertRaises(ValueError):
                fleet.benchmark(counts, duration)
        with (
            patch.object(fleet, "plan", return_value=(None, {})),
            self.assertRaises(ValueError),
        ):
            fleet.benchmark([1])
        with self.assertRaises(ValueError):
            fleet.gpu_benchmark(1)
        with self.assertRaises(ValueError):
            fleet.gpu_benchmark()
        self.spawn.assert_not_called()

    def test_benchmark_exit_cancel_and_empty(self):
        for gpu in [True, False]:
            fleet.save("config.json", dict(self.cfg, gpu="srb" if gpu else "off"))
            for kind in ["exit", "cancel", "empty", "sample"]:
                self.child.poll.return_value = 1 if kind == "exit" else None
                self.child.stdout = io.StringIO(
                    "total: 2 H/s\ntotal: 1 H/s P:" + "9" * 400 + "W\n"
                    if kind == "sample" and gpu
                    else ""
                )

                def clock():
                    if kind == "cancel":
                        fleet.save("control.json", {"id": "interrupted"})
                    return next(times)

                times = iter([0, 1, 2, 400])
                with patch("time.monotonic", side_effect=clock):
                    if gpu and kind == "sample":
                        self.assertIsNone(fleet.gpu_benchmark()["watts"])
                    else:
                        with self.assertRaises(RuntimeError):
                            if gpu:
                                fleet.gpu_benchmark()
                            else:
                                fleet.benchmark([1])
                (self.home / "control.json").unlink(missing_ok=True)

    def test_worker_rotates_log_and_records_exit(self):
        fleet.save("control.json", dict(id="test", profile="normal"))
        self.out.write("x" * (4 * 1024**2 + 1))
        self.child.stdout = io.StringIO("Hashrate 34 H/s 2 3 4\nnoise\n")
        self.child.poll.return_value = 8
        self.child.returncode = 8
        with patch.object(fleet, "WIN", True), patch("platform_win.own_miner_processes") as job:
            fleet.run("test")
            job.assert_called_once()
        self.assertIn("exited 8", fleet.read("live.json", {})["error"])
        self.assertEqual(self.out.getvalue().count("xmrig"), 2)

    def test_gp_session_binding_and_message_budget(self):
        fleet.save("config.json", dict(self.cfg, gpu="srb"))
        fleet.save("control.json", dict(id="test", profile="gp102"))
        with (
            patch.object(Path, "exists", return_value=False),
            self.assertRaisesRegex(RuntimeError, "session missing"),
        ):
            fleet.run("test")
        self.child.stdout = io.StringIO("noise\n" * 405)
        self.child.poll.return_value = 1
        with patch.object(Path, "exists", return_value=True):
            fleet.run("test")
        self.assertIn("--disable-worker-watchdog", self.spawn.call_args.args[0])
        self.assertEqual(self.out.getvalue().count("srb status"), 400)
        self.assertNotIn("noise", self.out.getvalue())


class CommandPaths(Isolated):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(fleet, "boot_identity", return_value="boot-id"))
        self.enterContext(patch("time.sleep"))
        self.enterContext(
            patch.object(
                releases, "system_tool", side_effect=lambda name: str(self.home / name)
            )
        )
        self.spawn = self.enterContext(patch("subprocess.Popen"))
        self.spawn.return_value.poll.return_value = None
        self.enterContext(patch.object(fleet, "verify"))
        self.enterContext(patch.object(fleet, "status", return_value={"ok": True}))
        self.enterContext(patch.object(fleet, "RUN", [str(Path(__file__).absolute())]))

    def test_config_and_sync(self):
        for change in [dict(worker="!"), dict(quantus_kernel=3), dict(cpu_mode="other")]:
            with self.assertRaises(ValueError):
                fleet.validate(dict(self.cfg, **change))
        with self.assertRaises(ValueError):
            fleet.synchronize()
        fleet.save("cluster.json", {"member": "a"})
        with self.assertRaisesRegex(RuntimeError, "Sync"):
            fleet.configure(self.cfg)
        fleet.save("group-cache.json", {"settings": dict(self.cfg, algorithm="other")})
        with patch.object(fleet, "synchronize") as sync:
            fleet.action("configure", self.cfg)
            sync.assert_called_once()
            fleet.save("group-cache.json", {"settings": self.cfg})
            fleet.configure(self.cfg)
            sync.assert_called_once()
        self.assertEqual(fleet.cpu_target(dict(self.cfg, cpu=False)), "CPU off")
        self.assertIn("Solo", fleet.cpu_target(dict(self.cfg, cpu_mode="opca-solo")))
        self.assertIn("Pool", fleet.cpu_target(dict(self.cfg, cpu_mode="opca-pool")))

    def test_process_detection(self):
        with (
            patch.object(
                fleet,
                "os",
                SimpleNamespace(name="nt", cpu_count=lambda: 4, fsync=fleet.os.fsync),
            ),
            patch.object(fleet.sp, "CREATE_NO_WINDOW", 0, create=True),
            patch("subprocess.check_output", return_value='"' + releases.binary("xmrig") + '"'),
            self.assertRaisesRegex(RuntimeError, "External"),
        ):
            fleet.check_external()
        folder = self.home / "proc"
        folder.mkdir()
        p = folder / "comm"
        p.write_text("SRBMiner-MULTI")
        (folder / "cmdline").write_bytes(b"--disable-cpu\0")
        with (
            patch.object(fleet, "os", SimpleNamespace(name="posix")),
            patch.object(Path, "glob", return_value=[p, self.home / "gone"]),
        ):
            fleet.check_external(True)
            p.write_text(releases.binary("xmrig"))
            with self.assertRaises(RuntimeError):
                fleet.check_external()

    def test_control_guards(self):
        import syncmesh

        fleet.check_shared_gpu()
        fleet.save("cluster.json", {"member": "lab"})
        with (
            patch.object(fleet, "check_external"),
            patch.object(fleet, "synchronize", side_effect=syncmesh.Unavailable()),
        ):
            with self.assertRaises(syncmesh.Unavailable):
                fleet.start("normal")
            fleet.save("group-cache.json", {"settings": {}})
            with (
                patch.object(fleet, "RUN", ["relative"]),
                self.assertRaisesRegex(ValueError, "runner path"),
            ):
                fleet.start("normal")
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                fleet.start("normal")
            self.assertEqual(fleet.read("control.json", {})["pause"], "manual")
            self.spawn.return_value.poll.return_value = 2
            with self.assertRaisesRegex(RuntimeError, "Startup failed"):
                fleet.start("normal")
            log = self.home / "runner.log"
            (self.home / "duplicate").hardlink_to(log)
            with self.assertRaisesRegex(ValueError, "hardlink"):
                fleet.start("normal")

    def test_legacy_solo_and_switch(self):
        with self.assertRaises(ValueError):
            fleet.switch_legacy_cpu("opca-solo")
        fleet.save("legacy.json", {"managed": True})
        profile = dict(self.cfg, opca_address="Pa" + "A" * 96)
        fleet.save("config.json", dict(profile, gpu="srb"))
        with (
            patch.object(fleet, "synchronize"),
            patch.object(fleet, "check_external") as check,
            patch.object(fleet.nodes, "require_ready") as ready,
            patch("subprocess.run") as run,
        ):
            with self.assertRaisesRegex(ValueError, "Legacy"):
                fleet.switch_legacy_cpu("opca-solo")
            with self.assertRaisesRegex(ValueError, "normal profile"):
                fleet.start("normal")
            fleet.save("config.json", profile)
            run.return_value.returncode = 1
            with self.assertRaisesRegex(RuntimeError, "timeout"):
                fleet.action("opca-solo")
            check.assert_called_with(allow_gpu=True)
            self.assertEqual(ready.call_count, 2)
            self.assertEqual(run.call_count, 1)

    def test_driver_helper_recheck(self):
        import drivers
        import gp102

        with patch.object(drivers, "action", return_value="status"):
            self.assertEqual(fleet.action("driver-stock"), "status")
        with patch.object(fleet, "WIN", True), self.assertRaises(ValueError):
            fleet.action("driver-quantus")
        fleet.save("config.json", dict(self.cfg, gpu="srb"))
        (self.home / "sudo").touch()
        with (
            patch.object(fleet, "check_external"),
            patch.object(drivers, "bindings", return_value=[]),
            patch.object(gp102, "check_userspace"),
            patch.object(gp102, "ready", return_value=False) as ready,
            patch.object(releases, "trusted_root"),
            patch.object(gp102, "directory", return_value=self.home),
        ):
            with self.assertRaisesRegex(ValueError, "Install"):
                fleet.action("driver-quantus")
            if fleet.os.name == "posix":
                with self.assertRaisesRegex(ValueError, "Recheck"):
                    fleet.start("gp102")
                ready.return_value = True
                self.spawn.return_value.poll.return_value = 1
                with self.assertRaisesRegex(RuntimeError, "Startup failed"):
                    fleet.action("driver-quantus")
                self.assertIn("switch", self.spawn.call_args.args[0])
            with (
                patch.object(
                    fleet,
                    "os",
                    SimpleNamespace(name="nt", cpu_count=lambda: 4, fsync=fleet.os.fsync),
                ),
                patch.dict("sys.modules", {"msvcrt": MagicMock()}),
                self.assertRaisesRegex(ValueError, "Linux only"),
            ):
                fleet.start("gp102")

    def test_stop_and_recovery_timeout(self):
        fleet.save("control.json", dict(profile="gp102"))
        with patch.object(Path, "exists", side_effect=[True, False, False]):
            self.assertEqual(fleet.stop(True), {"ok": True})
        with (
            patch.object(Path, "exists", return_value=True),
            self.assertRaisesRegex(RuntimeError, "not confirmed"),
        ):
            fleet.stop(True)

    def test_autostart_mocked_windows_encoding(self):
        with (
            patch.object(fleet, "WIN", True),
            patch.dict(fleet.os.environ, APPDATA=str(self.home)),
        ):
            with patch.object(fleet, "RUN", ["%TEMP%"]), self.assertRaises(ValueError):
                fleet.autostart(True)
            with patch.object(Path, "write_text") as writer:
                fleet.autostart(True)
                self.assertIn("boot", writer.call_args.args[0])
            self.assertFalse(fleet.autostart(False)["autostart"])

    def test_control_routing(self):
        fleet.save("control.json", dict(cpu_mode="opca-solo"))
        with patch.object(fleet.nodes, "control", return_value="stopped"):
            self.assertEqual(fleet.action("node-stop"), "stopped")
        with patch.object(fleet, "apply_best", return_value="saved"):
            self.assertEqual(fleet.action("apply"), "saved")
        fleet.action("status")
        with patch.object(releases, "refresh") as refresh:
            fleet.save("config.json", dict(self.cfg, opca_address="Pa" + "B" * 96))
            fleet.action("check")
            self.assertIn("opca", refresh.call_args.args[1])

    def test_console_and_main(self):
        import runpy

        import console

        with patch("builtins.input", return_value="q"):
            runpy.run_module("console", run_name="__main__")
        with (
            patch.object(fleet, "synchronize", return_value={"role": "Master"}) as sync,
            patch.object(fleet, "group_status", return_value={"role": "Master"}),
        ):
            for reply in ("NO", "YES"):
                with patch(
                    "builtins.input", side_effect=[""] * len(fleet.syncmesh.FIELDS) + [reply]
                ):
                    console.edit()
            self.assertEqual(sync.call_args.args[0], "publish")
            fleet.save("config.json", dict(self.cfg, opca_address="Pa" + "A" * 96))
            with patch("builtins.input", return_value="NO"):
                console.execute("opca-pool")
        with (
            patch("builtins.input", return_value="YES"),
            patch.object(fleet, "action", return_value="demo"),
            patch.object(releases, "trusted_root"),
            patch.object(releases, "reject_links") as reject,
            patch.object(releases, "system_tool", return_value="synthetic-sudo"),
            patch("subprocess.run") as proc,
        ):
            self.assertEqual(console.execute("normal"), "demo")
            fleet.save("legacy.json", dict(managed=True))
            self.assertEqual(console.execute("normal"), "Normal profile requested")
            reject.assert_any_call(fleet.Path("/usr/local/sbin/mining-profile"))
            proc.assert_called_once()
        with patch("dashboard.show") as show:
            self.cli("gui")
            show.assert_called_once()
        with patch.object(fleet, "run") as worker:
            self.cli("run", "demo")
            worker.assert_called_once_with("demo")
        self.cli("preview")
        with (
            patch.object(fleet, "WIN", True),
            patch("platform_win.own_miner_processes") as job,
            patch("builtins.input", return_value="YES"),
            patch.object(fleet, "gpu_benchmark", return_value={}),
        ):
            self.cli("gpu-bench")
            job.assert_called_once()
        (self.home / "config.json").unlink()
        with (
            patch("builtins.input", side_effect=["example", "YES"]),
            patch.object(fleet, "configure", return_value={}) as configure,
        ):
            self.cli("init")
            configure.assert_called_once()
        with (
            patch("sys.argv", ["fleet", "preview"]),
            patch.object(Path, "home", return_value=self.home),
            self.assertRaises(SystemExit),
        ):
            runpy.run_module("fleet", run_name="__main__")
