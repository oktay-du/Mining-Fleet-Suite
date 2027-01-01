"""Offline group synchronization, remote devices and local adapters."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import devices
import fleet
import nodes
import releases
import syncmesh as mesh
from test_workflows import Isolated, mapping


class Sync(Isolated):
    def setUp(self):
        super().setUp()
        self.cluster = dict(member="lab", group="demo", endpoints=["127.0.0.1", "127.0.0.2"])
        fleet.save("cluster.json", self.cluster)
        self.fields = {k: self.cfg[k] for k in mesh.FIELDS}
        self.row = dict(master="lab", revision=7, settings=self.fields)
        with patch.object(mesh.ssl, "create_default_context"):
            self.group = mesh.Group(self.home, self.cluster)

    def test_quorum_retry_and_close(self):
        one, two = MagicMock(), MagicMock()
        one.request.side_effect = OSError("gone")
        reply = two.getresponse.return_value
        reply.status = 200
        reply.read.return_value = json.dumps(
            {
                "header": {"revision": 7},
                "kvs": [{"value": mesh.b64(json.dumps(self.row)), "mod_revision": "7"}],
            }
        ).encode()
        with patch("http.client.HTTPSConnection", side_effect=[one, two]):
            self.assertEqual(self.group.latest(), self.row)
        one.close.assert_called_once()
        two.close.assert_called_once()
        self.assertFalse(json.loads(two.request.call_args.args[2])["serializable"])

    def test_quorum_bad_responses(self):
        with patch("http.client.HTTPSConnection") as connect:
            reply = connect.return_value.getresponse.return_value
            for status, body in [
                (503, b""),
                (200, b"!"),
                (200, b'{"header":1,"error":"denied"}'),
            ]:
                reply.status = status
                reply.read.return_value = body
                with self.assertRaises(mesh.Unavailable):
                    self.group.latest()
            self.assertEqual(connect.return_value.close.call_count, 6)
            with (
                patch("time.monotonic", side_effect=[0, 6]),
                self.assertRaises(mesh.Unavailable),
            ):
                self.group.latest()
            self.assertEqual(connect.call_count, 6)

    def test_malformed_group_data(self):
        for row in [
            dict(self.row, settings=dict(self.fields, threads=5)),
            dict(self.row, master="invalid name"),
        ]:
            with (
                patch.object(
                    self.group,
                    "call",
                    return_value={"kvs": [{"value": mesh.b64(json.dumps(row))}]},
                ),
                self.assertRaises(ValueError),
            ):
                self.group.latest()

    def test_publish_revision_guards_and_takeover(self):
        g = self.group
        with patch.object(g, "latest", return_value=None), patch.object(g, "write") as write:
            for cmd in ("sync", "publish", "takeover"):
                with self.assertRaises(RuntimeError):
                    g.change(cmd, None, self.cfg)
            g.change("initialize", None, self.cfg)
            write.assert_called_once_with(None, self.fields)
        with (
            patch.object(g, "latest", return_value=self.row),
            patch.object(g, "write") as write,
        ):
            for cmd in ("takeover", "sync", "publish"):
                self.assertEqual(g.change(cmd, self.row, self.cfg), self.row)
            for cmd in ("initialize", "publish"):
                with self.assertRaises(RuntimeError):
                    g.change(cmd, dict(self.row, revision=5), self.cfg)
            write.assert_not_called()
            g.change("publish", self.row, dict(self.cfg, algorithm="demo"))
            write.assert_called_once_with(self.row, dict(self.fields, algorithm="demo"))
        other = dict(self.row, master="other")
        with patch.object(g, "latest", return_value=other), patch.object(g, "write") as write:
            with self.assertRaises(RuntimeError):
                g.change("publish", other, self.cfg)
            g.change("takeover", other, dict(self.cfg, algorithm="wrong"))
            write.assert_called_once_with(other, self.fields)

    def test_cache_not_downgraded(self):
        with patch.object(mesh, "Group") as group:
            change = group.return_value.change
            change.return_value = self.row
            self.assertEqual(fleet.action("sync")["role"], "Master")
            self.assertEqual(fleet.synchronize()["revision"], 7)
            for row in [
                dict(self.row, revision=6),
                dict(self.row, master="other"),
                dict(self.row, settings={}),
            ]:
                change.return_value = row
                with self.assertRaises((ValueError, RuntimeError)):
                    fleet.synchronize()
                self.assertEqual(fleet.read("group-cache.json"), self.row)


class NetworkFixtures(Isolated):
    def test_neighbor_cache_filter(self):
        rows = [
            "127.0.0.1",
            "169.254.0.4",
            "8.8.8.8",
            "bad",
            "10.0.0.20",
            "10.0.0.2",
            "10.0.0.2",
        ]
        data = "\n".join(ip + " dev test lladdr 00:11:22:33:44:55" for ip in rows)
        with (
            patch.object(releases, "system_tool", return_value="fake"),
            patch("subprocess.run") as run,
        ):
            run.return_value.stdout = data + "\n10.0.0.7 failed"
            self.assertEqual(devices.nearby(), ["10.0.0.2", "10.0.0.20"])
            self.assertEqual(run.call_args.args[0][1:], ["-4", "neigh", "show"])

    def test_registration_and_source_copy(self):
        dev = devices.target("lab", "Linux")
        with (
            patch.object(releases, "system_tool", side_effect=lambda name: "fake-" + name),
            patch("subprocess.run") as run,
        ):
            result = run.return_value
            result.returncode = 0
            result.stdout = "two hosts"
            with self.assertRaises(ValueError):
                devices.register(dev)
            result.stdout = "lab-host"
            self.assertEqual(devices.register(dev), "lab-host")
            with self.assertRaises(ValueError):
                devices.remote("lab", "install")
            run.side_effect = [
                MagicMock(returncode=0, stdout=s)
                for s in ["posix 1", "", "", '{"installed":true}']
            ]
            self.assertEqual(devices.remote("lab", "install"), {"installed": True})
            args = run.call_args_list[-2].args[0]
            self.assertEqual(args[0], "fake-scp")
            self.assertEqual(args[-1], "lab:" + devices.REMOTE + "/")
            self.assertNotIn(str(self.home / "config.json"), args)
            self.assertIn(str(fleet.ROOT / "fleet.py"), args)

    def test_poll_partial_failure(self):
        fleet.save("devices.json", {k: devices.target(k, "Linux") for k in ["lab", "bad"]})

        def fake(dev, *args):
            if dev["host"] == "bad":
                raise OSError("offline")
            return '{"ready":true}'

        with patch.object(devices, "ssh", side_effect=fake):
            self.assertEqual(
                devices.poll(), {"lab": {"ready": True}, "bad": {"error": "offline"}}
            )

    def test_explicit_windows_device_routes(self):
        fleet.save("devices.json", {"lab": devices.target("lab", "Windows")})
        with patch.object(devices, "ssh", return_value="{}") as ssh:
            for action, seconds in (
                ("settings-read", 35),
                ("settings-apply", 3000),
                ("driver-quantus", 200),
                ("driver-install", 2800),
                ("driver-status", 35),
                ("update", 300),
            ):
                devices.remote("lab", action)
                self.assertTrue(ssh.call_args.args[1].startswith("python "))
                self.assertEqual(
                    ssh.call_args.kwargs.get("timeout", ssh.call_args.args[-1]), seconds
                )
            devices.remote("lab", "reboot")
            self.assertEqual(ssh.call_args.args[1], "shutdown.exe /r /t 0")

    def test_legacy_status_and_pause(self):
        dev = devices.target("lab", "Legacy Linux")
        fleet.save("devices.json", {"lab": dev})
        log = (
            "lab\nenabled\nready\nUNIT=mining-cpu\nspeed 10s 2 kH/s\nUNIT=mining-gpu\n#0 Demo GPU 5 MH/s ok\nHashrate 5 MH/s 8 1 0\nSUITE="
            + json.dumps({"active": ["opca"], "group": {"revision": 2}})
        )
        with patch.object(devices, "ssh", return_value=log) as ssh:
            status = mapping(devices.remote("lab", "status"))
            self.assertEqual(status["active"], ["xmrig", "mining-gpu", "opca"])
            self.assertEqual(status["stats"]["xmrig"]["hs"], 2000)
            gpu = status["stats"]["mining-gpu"]
            self.assertEqual(gpu["accepted"], 8)
            self.assertEqual(gpu["cards"]["0"], "Demo GPU 5.0 MH/s")
            for mode, pause in [("disabled", "manual"), ("enabled", "boot")]:
                ssh.return_value = f"lab\n{mode}\npaused"
                self.assertEqual(mapping(devices.legacy(dev, "status"))["pause"], pause)
            ssh.return_value = '{"ok":true}'
            self.assertEqual(devices.legacy(dev, "check"), {"ok": True})
            ssh.return_value = ""
            self.assertEqual(devices.legacy(dev, "disable"), "OK")
            self.assertIn("disable >/dev/null || exit 1", ssh.call_args.args[1])
            with self.assertRaises(ValueError):
                devices.legacy(dev, "install")

    def test_node_rpc_closes_on_error(self):
        with patch("http.client.HTTPConnection") as connect:
            conn = connect.return_value
            reply = conn.getresponse.return_value
            reply.status = 503
            with self.assertRaisesRegex(RuntimeError, "503"):
                nodes.rpc("get_info")
            reply.status = 200
            reply.read.return_value = b'{"status":"busy"}'
            with self.assertRaisesRegex(RuntimeError, "not ready"):
                nodes.rpc("get_info")
            reply.read.return_value = b'{"status":"OK"}'
            self.assertEqual(nodes.rpc("get_info")["status"], "OK")
            self.assertEqual(conn.close.call_count, 3)
            connect.assert_called_with("127.0.0.1", 29961, timeout=1.2)

    def test_registered_node_lifecycle(self):
        exe = self.home / nodes.EXE
        exe.write_bytes(b"synthetic")
        exe.chmod(0o700)
        fleet.action("node-add", str(exe))
        info = dict(online=False, state="offline", managed=False)
        with (
            patch.object(nodes, "status", return_value=info),
            patch.object(nodes, "programs", return_value=set()) as programs,
            patch("subprocess.Popen") as spawn,
            patch("time.sleep"),
            patch.object(nodes, "rpc", return_value={"active": False}) as rpc,
        ):
            child = spawn.return_value
            child.pid = 321
            child.poll.return_value = None
            fleet.action("node-start")
            args = spawn.call_args.args[0]
            self.assertEqual(args[args.index("--rpc-bind-ip") + 1], nodes.HOST)
            self.assertIn("--no-igd", args)
            self.assertEqual(fleet.read("node.json", {})["pid"], 321)
            info.update(online=True, managed=True)
            programs.return_value = {321}
            with (
                patch.object(nodes, "owns_port", return_value=False),
                self.assertRaisesRegex(RuntimeError, "changed"),
            ):
                fleet.action("node-stop")
            rpc.assert_called_once_with("mining_status")
            with patch.object(nodes, "owns_port", side_effect=[True, True, False]):
                fleet.action("node-stop")
            rpc.assert_called_with("stop_daemon", timeout=4)
            self.assertNotIn("pid", fleet.read("node.json", {}))


class Services(Isolated):
    def test_local_model_requires_free_gpu(self):
        import suite_link as link

        with (
            patch.object(link, "prefs", return_value={"ai": True}),
            patch.object(link, "local") as local,
        ):
            local.return_value = {"ok": True, "data": {"gpu_lock": {"active": True}}}
            with self.assertRaisesRegex(ValueError, "reserved"):
                link.model("model-summary", "demo")
            local.assert_called_once_with(7861, "/health")
            local.return_value = {"data": [{"id": "demo"}, {"id": 1}, None]}
            self.assertEqual(link.model("model-list"), ["demo"])
            ready = {"ok": True, "data": {"gpu_lock": {"active": False}}}
            local.side_effect = [
                ready,
                {"choices": [{"message": {"content": "answer"}}]},
                ready,
                {"choices": []},
            ]
            self.assertEqual(link.model("model-summary", "demo"), "answer")
            self.assertTrue(
                local.call_args.args[2]["messages"][0]["content"].startswith("Summarize")
            )
            with self.assertRaisesRegex(ValueError, "No text"):
                link.model("model-summary", "demo")

    def test_http_errors_are_bounded_and_closed(self):
        import suite_link as link

        with patch("http.client.HTTPConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            for status, payload in [(403, b"{}"), (200, b"bad"), (200, b"x" * 1048577)]:
                reply.status = status
                reply.read.return_value = payload
                with self.assertRaises(ValueError):
                    link.local(7861, "/health")
            reply.read.return_value = b'{"ok":true}'
            self.assertEqual(link.local(8091, "/fixture", {"test": True}), {"ok": True})
            self.assertEqual(conn.return_value.close.call_count, 4)
            self.assertEqual(conn.return_value.request.call_args.args[0], "POST")

    def test_release_lookup_redirect_and_missing_repository(self):
        from urllib.error import HTTPError

        import suite_link as link

        with patch.object(releases, "fetch") as fetch:
            fetch.return_value.__enter__.return_value.url = "https://example.invalid"
            with self.assertRaisesRegex(ValueError, "redirected"):
                link.check_release()
            fetch.side_effect = HTTPError(
                "https://example.invalid", 404, "missing", MagicMock(), None
            )
            self.assertIn("No public", link.check_release()["status"])
            fetch.side_effect = OSError("unreachable")
            with self.assertRaisesRegex(ValueError, "unreachable"):
                link.check_release()

    def test_windows_job_cleanup_on_assignment_failure(self):
        import platform_win as win

        kernel = MagicMock()
        kernel.CreateJobObjectW.return_value = 45
        kernel.AssignProcessToJobObject.return_value = 0
        with (
            patch.object(win, "os", SimpleNamespace(name="nt")),
            patch.object(win.ctypes, "WinDLL", create=True, return_value=kernel),
            patch.object(win.ctypes, "get_last_error", create=True, return_value=5),
            patch.object(win.ctypes, "WinError", create=True, side_effect=OSError("denied")),
        ):
            with self.assertRaisesRegex(OSError, "denied"):
                win.own_miner_processes()
            kernel.CloseHandle.assert_called_once_with(45)
            kernel.AssignProcessToJobObject.return_value = 1
            win.own_miner_processes()
            self.assertEqual(kernel.CloseHandle.call_count, 1)
            self.assertEqual(kernel.SetInformationJobObject.call_args.args[1], 9)

    def test_windows_boot_identifier_rejects_short_output(self):
        import platform_win as win

        api = MagicMock()

        def query(kind, buf, length, size):
            self.assertEqual(length, 64)
            self.assertEqual(kind, 90)
            size._obj.value = 16
            buf.raw = bytes(64)
            return 0

        with (
            patch.object(win, "os", SimpleNamespace(name="nt")),
            patch.object(win.ctypes, "WinDLL", create=True, return_value=api),
        ):
            api.NtQuerySystemInformation.return_value = 0
            with self.assertRaises(OSError):
                win.boot_identity()
            api.NtQuerySystemInformation.side_effect = query
            self.assertEqual(win.boot_identity(), "00000000-0000-0000-0000-000000000000")

    def test_settings_and_control_dispatch(self):
        import optimizer

        with (
            patch.object(optimizer, "execute", return_value="ok") as op,
            patch.object(optimizer, "inventory", return_value={"cards": []}),
        ):
            self.assertEqual(fleet.action("settings-read"), {"cards": []})
            self.assertEqual(fleet.action("settings-apply", {"task": "demo"}), "ok")
            op.assert_called_once_with({"task": "demo"})
        with (
            patch.object(fleet, "start") as start,
            patch.object(fleet, "stop") as stop,
            patch.object(fleet, "autostart") as auto,
        ):
            for command in [
                "start",
                "light",
                "boot",
                "opca-solo",
                "opca-pool",
                "stop",
                "disable",
                "auto-on",
                "auto-off",
            ]:
                fleet.action(command)
            self.assertEqual(
                start.call_args_list,
                [
                    call("normal"),
                    call("light"),
                    call(None),
                    call("opca-solo"),
                    call("opca-pool"),
                ],
            )
            self.assertEqual(stop.call_args_list, [call(False), call(True)])
            self.assertEqual(auto.call_args_list, [call(True), call(False)])
            with self.assertRaisesRegex(ValueError, "Unknown"):
                fleet.action("bad")

    def test_install_node_refusals_and_registration(self):
        external = self.home / nodes.EXE
        external.touch()
        fleet.save("node.json", {"exe": str(external)})
        with (
            patch.object(nodes, "programs", return_value={1}) as programs,
            patch.object(nodes, "status", return_value={"online": False}),
            patch.object(releases, "refresh", return_value={"ok": True}) as refresh,
            patch.object(nodes, "register") as register,
        ):
            with self.assertRaisesRegex(ValueError, "External"):
                fleet.action("node-install")
            fleet.save("node.json", {})
            with self.assertRaisesRegex(ValueError, "running"):
                fleet.action("node-install")
            refresh.assert_not_called()
            programs.return_value = set()
            self.assertEqual(fleet.action("node-install"), {"ok": True})
            register.assert_called_once_with(
                self.home / "node" / nodes.EXE, fleet.read, fleet.save
            )
