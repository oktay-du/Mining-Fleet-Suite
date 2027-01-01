"""Local protocol, preferences, device identity and entry point boundaries."""

import io
import json
import struct
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import fleet
import gpu_guard as guard
import i18n
import releases
import suite_link as link
import syncmesh as mesh
import vbios
from test_workflows import Isolated


class Protocol(Isolated):
    def test_settings_and_status(self):
        link.save_pref("language", "de")
        self.assertEqual(i18n.language(), "de")
        fleet.save(link.PREFS, [])
        self.assertEqual(i18n.language(), "en")
        fleet.save(link.PREFS, {})
        with self.assertRaises(ValueError):
            link.save_pref("start_view", "invalid")
        s = link.Session()
        self.assertEqual(s.run("ui-routes", {}), link.ROUTES)
        self.assertEqual(s.run("app.update.status", {}), link.update_info())
        with self.assertRaises(ValueError):
            s.run("ui-navigate", {"route": "bad"})
        with self.assertRaises(ValueError):
            s.run("app.update.check", {}, True)
        with patch.object(link, "check_release", return_value={"ok": True}):
            self.assertEqual(s.run("app.update.check", {}), {"ok": True})

    def test_model_contract(self):
        with patch.object(link, "local") as request:
            with self.assertRaises(ValueError):
                link.model("model-list")
            request.assert_not_called()
            link.save_pref("ai", True)
            for result in [{}, {"ok": True, "data": {}}]:
                request.return_value = result
                with self.assertRaises(ValueError):
                    link.health()
            with self.assertRaises(ValueError):
                link.model("model-list")
            with self.assertRaises(ValueError):
                link.model("model-answer", "a" * 32001)
            ready = {"ok": True, "data": {"gpu_lock": {"active": False}}}
            request.return_value = ready
            self.assertEqual(
                link.Session().run("suite-status", {}), {"online": True, "gpu_lock": False}
            )
            for invalid in [3, {}]:
                request.side_effect = [ready, {"choices": [{"message": {"content": invalid}}]}]
                with self.assertRaisesRegex(ValueError, "No text"):
                    link.model("model-answer", "demo")

    def test_cli_formats(self):
        for argv in [
            ["commands"],
            ["schema", "capabilities"],
            ["call", "capabilities", "{}"],
            ["ui-navigate", "help"],
            ["ui-current"],
            ["model-answer", "-"],
            ["bad"],
            ["bad", "flag"],
        ]:
            with (
                patch("sys.stdin", io.StringIO("demo")),
                patch("sys.stdout", new=io.StringIO()) as out,
                patch.object(link, "model", return_value="answer"),
            ):
                if argv[0] == "bad":
                    with self.assertRaises(SystemExit) as err:
                        link.main(argv)
                    self.assertEqual(err.exception.code, 2)
                else:
                    link.main(argv)
                self.assertEqual(json.loads(out.getvalue())["ok"], argv[0] != "bad")
        incoming = io.TextIOWrapper(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'))
        with (
            incoming,
            patch("sys.stdin", incoming),
            patch("sys.stdout", new=io.StringIO()) as out,
        ):
            link.main(["mcp"])
            self.assertEqual(json.loads(out.getvalue())["result"], {})

    def test_rpc_capacity_and_schema(self):
        s = link.Session()
        msg = dict(jsonrpc="2.0", method="tools/call", id=1, params={"name": "ui_back"})
        self.assertEqual(s.rpc([])["error"]["code"], -32600)
        self.assertEqual(s.rpc(dict(msg, params=[]))["error"]["code"], -32602)
        self.assertEqual(s.rpc(dict(msg, method="unknown"))["error"]["code"], -32601)
        self.assertTrue(s.rpc(dict(msg, id=True))["result"]["isError"])
        s.actions.update({i: (None, None) for i in range(5, 4101)})
        self.assertTrue(s.rpc(msg)["result"]["isError"])
        self.assertEqual(s.stack, ["overview"])

    def test_release_metadata(self):
        with patch.object(releases, "fetch") as fetch:
            response = fetch.return_value.__enter__.return_value
            response.url = "https://api.github.com/repos/" + link.REPO + "/releases/latest"
            response.read.return_value = b'{"tag_name":"v99.0.0","assets":[]}'
            self.assertIn("No unique", link.check_release()["status"])
            error = HTTPError(response.url, 503, "down", MagicMock(), None)
            self.addCleanup(error.close)
            fetch.side_effect = error
            with self.assertRaisesRegex(ValueError, "503"):
                link.check_release()

    def test_group_revisions(self):
        with self.assertRaises(ValueError):
            mesh.Group(self.home, {"member": "!"})
        with patch.object(mesh.ssl, "create_default_context"):
            g = mesh.Group(self.home, dict(member="a", group="g", endpoints=[]))
        with patch.object(g, "call", return_value={}) as api:
            self.assertIsNone(g.latest())
            api.return_value = {
                "responses": [{"response_range": {"kvs": [{"value": "other"}]}}]
            }
            with self.assertRaises(RuntimeError):
                g.write(None, {})
            api.return_value = {"succeeded": True, "header": {"revision": "21"}}
            self.assertEqual(g.write(None, {})["revision"], 21)

    def test_active_reservation(self):
        self.assertFalse(guard.number("60"))
        with self.assertRaises(ValueError):
            guard.Guard(1, 86, 1, 2)
        policy = guard.Guard(1, 75, 1, 2)
        self.assertFalse(policy.observe("unknown", None, 1))
        sample = guard.Sample("gpu", 1, 100, 50, "ac", True)
        self.assertTrue(policy.acquire("id", "gpu", [sample], 1, 1, True))
        self.assertTrue(policy.observe("id", guard.Sample("gpu", 2, 98, 60, "ac", False), 2))
        self.assertFalse(policy.observe("id", sample, 2))

    def test_rom_headers(self):
        p = self.home / "synthetic.bin"
        data = bytearray(512)
        data[:2] = b"\x55\xaa"
        data[-4:] = b"PCIR"
        data[128:132] = b"PCIR"
        p.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "PCI ID"):
            vbios.inspect_rom(p)
        struct.pack_into("<HH", data, 132, 0x1002, 0x67DF)
        struct.pack_into("<H", data, 72, 160)
        data[162:168] = b"\x01\x01ATOM"
        struct.pack_into("<HH", data, 184, 1, 2)
        p.write_bytes(data)
        self.assertEqual(vbios.inspect_rom(p)["sub"], "0001:0002")
        data[:4] = b"NVGI"
        struct.pack_into("<HH", data, 132, 0x10DE, 0x1C03)
        struct.pack_into("<HH", data, 12, 1, 3)
        p.write_bytes(data)
        self.assertEqual(vbios.inspect_rom(p)["sub"], "0001:0003")

    def test_board_hints_do_not_prove_compatibility(self):
        def card(key):
            a, b, c = key.split(":", 2)
            return dict(vendor=a, code=b, sub=c)

        z = card("10de:1c03:19da:1438")
        rom = dict(ids=["10de:1c03"], sub=z["sub"], labels=[], boards=[], memory=[])
        self.assertIn("unconfirmed", vbios.compare(z, rom))
        rom.update(boards=["PG410 SKU 30"])
        self.assertIn("Different version", vbios.compare(z, rom))
        rom.update(labels=["86.06.0E.00.0E"])
        self.assertIn("completeness", vbios.compare(z, rom))
        rom.update(sha256=next(iter(vbios.ZOTAC_1438)))
        self.assertIn("unverified", vbios.compare(z, rom))
        self.assertIn("Wrong board", vbios.compare(z, dict(rom, sub="aaaa:bbbb")))
        for key, ref in vbios.BOARDS.items():
            c = card(key)
            vbios.links(c)
            if c == z:
                continue
            r = dict(ids=[key[:9]], labels=[], memory=[])
            self.assertIn("Installed BIOS", vbios.compare(dict(c, vbios="unknown"), r))
            self.assertIn("Reference version", vbios.compare(c, r))
            r.update(labels=[ref[1]], memory=[ref[2]])
            self.assertIn("unconfirmed", vbios.compare(c, r))
            self.assertIn("unverified", vbios.compare(c, dict(r, sub=c["sub"])))
        self.assertIn("Vix · Documentation", vbios.links(card("10de:2182:aaaa:bbbb")))
        self.assertIn(
            "No verified", vbios.compare(card("abcd:efgh:abcd:efgh"), {"ids": ["abcd:efgh"]})
        )

    def test_session_call_contracts(self):
        """Both declarations must accept the documented calls and leave dispatch to run."""
        import inspect
        from typing import get_args, get_overloads, get_type_hints

        session = link.Session()
        specific, general = get_overloads(link.Session.run)
        commands = get_args(get_type_hints(specific)["k"])
        self.assertIn("ui-navigate", commands)
        for declaration, names in [(specific, commands), (general, ("ui-routes",))]:
            signature = inspect.signature(declaration)
            self.assertEqual(
                list(signature.parameters), list(inspect.signature(link.Session.run).parameters)
            )
            self.assertIs(signature.parameters["via_mcp"].default, False)
            for name in names:
                args = {"route": "help"} if name == "ui-navigate" else {}
                before = session.stack.copy()
                self.assertIsNone(declaration(session, name, args, via_mcp=True))
                self.assertEqual(session.stack, before)
                answer = session.run(name, args, via_mcp=True)
                self.assertIsInstance(answer, dict)
        self.assertEqual(session.stack, ["overview", "help"])
