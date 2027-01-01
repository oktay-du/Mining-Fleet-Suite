import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fleet
import matrix_updater as up
import suite_link as link
import vbios
from test_safety import fixture


class SuiteTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.temp = Path(d.name)
        h = patch.object(fleet, "HOME", self.temp / "settings")
        h.start()
        self.addCleanup(h.stop)

    def test_settings_extend_the_shared_menu(self):
        common = [
            "general",
            "presentation",
            "accessibility",
            "ai",
            "interfaces",
            "privacy",
            "update",
            "about",
        ]
        self.assertEqual(list(link.COMMON_SETTINGS), common)
        self.assertFalse(set(common) & set(link.APP_SETTINGS))
        self.assertTrue(
            {"settings." + k for k in common + ["mining", "devices", "ssh"]} <= set(link.ROUTES)
        )

    def test_preferences_never_replace_profile_or_extension_fields(self):
        fleet.save("config.json", dict(fleet.EXAMPLE, worker="my-rig", threads=4))
        fleet.save("devices.json", {"rig": {"kind": "Linux"}})
        files = ["config.json", "devices.json"]
        previous = [(fleet.HOME / f).read_bytes() for f in files]
        fleet.save(link.PREFS, {"matrix": False, "extension": {"profiles": [1, 2]}})
        link.save_pref("start_view", "settings.mining")
        link.save_pref("high", True)
        self.assertEqual(link.prefs()["extension"], {"profiles": [1, 2]})
        self.assertFalse(link.prefs()["matrix"])
        self.assertEqual(link.prefs()["start_view"], "settings.mining")
        with self.assertRaises(ValueError):
            link.save_pref("threads", 8)
        self.assertEqual(previous, [(fleet.HOME / f).read_bytes() for f in files])

    def test_private_capabilities_without_components(self):
        session = link.Session()
        with (
            patch.object(link, "local") as service,
            patch.dict(sys.modules, {"torch": None, "triton": None, "unsloth": None}),
            patch.object(
                fleet, "read", return_value={"ai": True, "mcp_ai": False, "path": "SECRET"}
            ),
        ):
            info = session.run("capabilities", {}, via_mcp=True)
            data = info["systemCapabilities"]
            if not isinstance(data, dict):
                self.fail("Missing capability object")
            self.assertEqual(data["optional"]["cuda"], "not-probed")
            self.assertFalse(data["localAI"]["mcpModelAllowed"])
            self.assertNotIn("SECRET", json.dumps(info))
            self.assertNotIn("pythonDllPath", json.dumps(info))
            with self.assertRaises(ValueError):
                session.run("model-list", {}, via_mcp=True)
            service.assert_not_called()

    def test_cross_platform_stdio(self):
        def invoke(args, data=""):
            out = io.StringIO()
            with (
                patch.object(sys, "argv", ["MiningFleet", *args]),
                patch.object(sys, "stdin", io.StringIO(data)),
                contextlib.redirect_stdout(out),
            ):
                fleet.main()
            return out.getvalue()

        self.assertIn(link.VERSION, invoke(["--version"]))
        info = json.loads(invoke(["--cli", "capabilities"]))["data"]
        self.assertEqual(list(json.loads(invoke(["--cli"]))["data"]), info["commands"])
        request = {"jsonrpc": "2.0", "method": "initialize", "id": 1}
        queries = [
            request,
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            dict(request, method="tools/list", id=2),
            dict(request, method="tools/call", id=3, params={"name": "capabilities"}),
            dict(request, method="tools/call", id=4, params={"name": "start"}),
        ]
        lines = "\n".join(map(json.dumps, queries)) + "\n"
        raw = invoke(["--mcp"], lines)
        self.assertEqual(raw, invoke(["--cli", "mcp"], lines))
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual([r["id"] for r in rows], [1, 2, 3, 4])
        self.assertEqual(rows[0]["result"]["serverInfo"]["version"], link.VERSION)
        self.assertEqual(len(rows[1]["result"]["tools"]), len(info["commands"]))
        self.assertEqual(json.loads(rows[2]["result"]["content"][0]["text"]), info)
        self.assertTrue(rows[3]["result"]["isError"])

    def test_example_cannot_start(self):
        c = dict(fleet.EXAMPLE, worker="demo")
        with self.assertRaisesRegex(ValueError, "payout"):
            fleet.prepare(c)
        self.assertFalse((fleet.HOME / "launch.json").exists())
        fleet.require_payout(dict(c, account="offline"))

    def test_mcp(self):
        s = link.Session()
        req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}

        def tool(name, args):
            req["id"] += 1
            return s.rpc(dict(req, params={"name": name, "arguments": args}))["result"]

        with patch.object(link, "local", side_effect=AssertionError):
            for name in [
                "start",
                "stop",
                "drivers",
                "suite_status",
                "model_list",
                "app__update__check",
            ]:
                self.assertTrue(tool(name, {})["isError"])
            self.assertIn(
                "settings.ai",
                tool("ui_navigate", {"route": "settings.ai"})["content"][0]["text"],
            )
            self.assertIn("overview", tool("ui_back", {})["content"][0]["text"])
            self.assertTrue(
                tool("ui_navigate", {"route": "settings.ai", "extra": True})["isError"]
            )
            self.assertFalse(s.run("fleet-status", {})["fresh"])

    def test_gpu_lock(self):
        with patch.object(link, "local") as call:
            with self.assertRaises(ValueError):
                link.model("model-answer", "test")
            call.assert_not_called()
            fleet.save(link.PREFS, {"ai": True})
            call.return_value = {"ok": True, "data": {"gpu_lock": {"active": True}}}
            with self.assertRaises(ValueError):
                link.model("model-answer", "test")
            call.assert_called_once_with(7861, "/health")
            call.side_effect = [
                {"ok": True, "data": {"gpu_lock": {"active": False}}},
                {"choices": [{"message": {"content": "ok"}}]},
            ]
            self.assertEqual(link.model("model-answer", "test"), "ok")
            self.assertEqual(call.call_args.args[:2], (18092, "/v1/chat/completions"))

    def test_offers(self):
        self.assertFalse(link.update_info()["install"])
        with self.assertRaises(ValueError):
            link.offer({"tag_name": "v1.2.3-rc"})
        a = {
            "tag_name": "v0.10.0",
            "assets": [
                {
                    "name": "mining-fleet-0.10.0-Matrix-Updater-0.1.0-win-x64.exe",
                    "size": 123,
                }
            ],
        }
        with self.assertRaises(ValueError):
            link.offer(a)
        a["assets"][0]["digest"] = "sha256:" + "e" * 64
        self.assertEqual(link.offer(a)["bytes"], 123)
        self.assertNotIn("bytes", link.offer({"tag_name": "v0.0.1"}))

    def test_installer_name(self):
        with patch.object(up, "TOOL", "9.8.7"):
            self.assertEqual(link.windows_release_name("0.1.2"), "MiningFleet-0.1.2-x64")
        with self.assertRaises(ValueError):
            link.windows_release_name("../0.1.2")
        asset = {
            "name": "MiningFleet-1.2.3-x64.exe",
            "size": 4321,
            "digest": "sha256:" + "a" * 64,
        }
        release = {"tag_name": "v1.2.3", "assets": [asset]}
        self.assertEqual(link.offer(release)["bytes"], 4321)
        for invalid in (
            "MiningFleet-1.2.4-x64.exe",
            "MiningFleet-1.2.3-win-x64.exe",
            "MiningFleet-1.2.3-x64.exe.sha256",
            "MiningFleet-1.2.3-x86.exe",
        ):
            self.assertNotIn(
                "bytes", link.offer(dict(release, assets=[dict(asset, name=invalid)]))
            )
        legacy = dict(asset, name="mining-fleet-1.2.3-Matrix-Updater-0.1.1-win-x64.exe")
        self.assertNotIn("bytes", link.offer(dict(release, assets=[asset, legacy])))
        self.assertNotIn("bytes", link.offer(dict(release, assets=[asset, asset])))

    def test_offline(self):
        self.enterContext(patch.object(up, "LAYOUT", up.layout_hash([up.EXE])))
        root = self.temp / up.NAME
        src = self.temp / "src"
        src.mkdir()

        def package(n):
            (src / up.EXE).write_bytes(fixture(revision=len(n) + ord(n[0])))
            file = self.temp / (n + ".zip")
            up.pack(src, file)
            return file

        first, second = package("one"), package("two")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(up.change(root, False, first, lambda _: ""))
            self.assertFalse(root.exists())
            up.change(root, False, first, lambda _: "UPDATE")
            saved = up.inventory(root)
            up.change(root, False, second, lambda _: "UPDATE")
            self.assertNotEqual(saved, up.inventory(root))
            up.change(root, True, second, lambda _: "ROLLBACK")
            self.assertEqual(saved, up.inventory(root))
            (root / up.EXE).write_bytes(b"custom")
            with self.assertRaises(ValueError):
                up.change(root, False, second, lambda _: "UPDATE")
            self.assertEqual((root / up.EXE).read_bytes(), b"custom")
            with self.assertRaises(ValueError):
                up.plan(src, False, first)

    def test_zotac(self):
        card = {"vendor": "10de", "code": "1c03", "sub": "19da:1438"}
        self.assertEqual(len(vbios.ZOTAC_1438), 8)
        self.assertEqual(len([n for n in vbios.links(card) if n.startswith("Mini")]), 4)
        sample = dict(
            sub="19da:1438",
            ids=["10de:1c03"],
            boards=["PG410 SKU 30"],
            sha256=next(iter(vbios.ZOTAC_1438)),
        )
        self.assertIn("SHA-256", vbios.compare(card, sample))
        self.assertNotIn("SHA-256", vbios.compare(card, dict(sample, sub="19da:1440")))
