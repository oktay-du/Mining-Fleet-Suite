import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import devices
import fleet
import gp102
import gp102_session
import optimizer as o


class OptimizerTest(unittest.TestCase):
    def setUp(self):
        self.gpu = o.card(
            "0000:01:00.0", "10de", "28a0", "1462:13b9", "RTX 4060 Laptop GPU", "nvidia"
        )
        self.info = dict(
            os="Windows",
            cards=[self.gpu],
            arch="amd64",
            wsl=False,
            pascal_ready=False,
            source=False,
        )

    def test_catalog(self):
        self.assertEqual(len(o.INDEX), len(o.PROJECTS))
        self.assertIn("gpu_models.json", devices.PACKAGE)
        for k, a in o.MODELS["assets"].items():
            self.assertIn(k.split("-")[0], o.INDEX)
            self.assertRegex(a["sha"], r"^sha256:[a-f0-9]{64}$")
            self.assertTrue(a["url"].endswith("/" + a["name"]))
        for pci, name in o.MODELS["nvidia"].items():
            dev, _, sub = pci.partition(":")
            gpu = o.card("a", "10de", dev, sub, "", "nvidia")
            self.assertEqual(gpu["name"], name)
            for system in ["Linux", "Windows"]:
                info = dict(self.info, os=system, cards=[gpu])
                enabled = [
                    p["key"] for p in o.PROJECTS if p["default"] and not o.reason(p, gpu, info)
                ]
                for k in enabled:
                    self.assertFalse(any(o.conflicts(k, j) for j in enabled))

    def test_laptop(self):
        available = {p["key"] for p in o.PROJECTS if not o.reason(p, self.gpu, self.info)}
        self.assertTrue({"diag", "curve", "usb"} <= available)
        self.assertFalse(
            available & {"rs", "zihao", "ginza", "rebar", "ad103", "zag", "universal"}
        )
        self.assertTrue(
            o.reason(o.INDEX["zag"], self.gpu, dict(self.info, os="Linux", wsl=True))
        )
        self.assertTrue(o.reason(o.INDEX["curve"], dict(self.gpu, vendor="1002"), self.info))
        self.assertTrue(
            o.reason(
                o.INDEX["curve"],
                o.card("b", "10de", "ffff", "", "RTX 4060", "unknown"),
                self.info,
            )
        )

    def test_driver_filter(self):
        c = o.card("a", "10de", "1c03", "", "GTX 1060 6GB", "nvidia", "580.196.07")
        info = dict(self.info, os="Linux", cards=[c], source=True)
        self.assertFalse(o.reason(o.INDEX["rs"], c, info))
        self.assertTrue(o.reason(o.INDEX["rs"], dict(c, version="615"), info))
        self.assertTrue(o.reason(o.INDEX["curve"], dict(c, driver="nvidia_rs"), info))
        self.assertTrue(o.reason(o.INDEX["rs"], c, dict(info, source=False)))

    def test_exclusion(self):
        for a in o.INDEX:
            for b in o.INDEX:
                self.assertEqual(o.conflicts(a, b), o.conflicts(b, a))
        self.assertEqual(o.choose(["diag", "usb"], "aar"), ["diag", "aar"])
        self.assertEqual(o.choose(["curve", "zag"], "rs"), ["rs"])

    def test_no_manual_install_or_reboot(self):
        data = dict(
            self.info,
            fingerprint="x",
            legacy=False,
            managed=[],
            boot="nvidia",
            app=False,
            mining=False,
        )
        with (
            patch.object(fleet, "read", return_value=None),
            patch.object(o, "inventory", return_value=data),
            patch.object(o, "portable") as get,
        ):
            for keys in [["usb"], ["curve", "unknown"], ["rs"]]:
                with self.assertRaises(ValueError):
                    o.execute(
                        dict(
                            task="install",
                            bus=self.gpu["bus"],
                            keys=keys,
                            fingerprint="x",
                        )
                    )
            with self.assertRaises(ValueError):
                o.execute(
                    dict(
                        task="apply",
                        boot="nvidia_rs",
                        app=False,
                        mining=False,
                        reboot=True,
                        fingerprint="x",
                    )
                )
            with self.assertRaises(ValueError):
                o.execute(
                    dict(
                        task="apply",
                        boot="nvidia",
                        app=False,
                        mining=False,
                        reboot=True,
                        fingerprint="x",
                    )
                )
            with self.assertRaises(ValueError):
                o.execute(dict(task="apply", fingerprint="stale"))
            get.assert_not_called()

    def test_client_and_stale_master(self):
        with self.assertRaises(ValueError):
            o.authorize({"master": "a", "revision": 3}, {"master": "a", "revision": 2})
        with (
            patch.object(fleet, "read", return_value=True),
            patch.object(fleet, "synchronize", return_value={"role": "Client"}),
            patch.object(devices, "remote") as rpc,
        ):
            with self.assertRaises(ValueError):
                o.send("rig", "apply", {})
            rpc.assert_not_called()

    def test_startup(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(o, "app_path", return_value=Path(d) / "entry"),
            patch.object(fleet, "WIN", False),
            patch.object(fleet, "RUN", ["/usr/bin/python3", "/home/abc xyz/fleet.py"]),
        ):
            o.app_start(True)
            self.assertIn('"/home/abc xyz/fleet.py" gui', o.app_path().read_text())
            o.app_start(False)
            self.assertFalse(o.app_path().exists())

    def test_corruption(self):
        asset = o.MODELS["assets"]["diag-Windows"]

        class Response(io.BytesIO):
            url: str

        f = Response(b"0" * asset["size"])
        f.url = asset["url"]
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(fleet, "HOME", Path(d)),
            patch.object(o.releases, "fetch", return_value=f),
        ):
            with self.assertRaises(ValueError):
                o.portable("diag", "Windows", False)
            self.assertFalse(list(Path(d).rglob("*.exe")))

    def test_gp106(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bus = "test-slot"
            card = root / bus
            card.mkdir()
            rows = {bus: "0x1c03"}
            for field, value in {
                "vendor": "0x10de", "device": "0x1c03",
                "subsystem_vendor": "0x19da", "subsystem_device": "0x1438",
            }.items():
                (card / field).write_text(value)
            args = gp102_session.parameters(rows, "580.196.07", root)
            self.assertIn(f"vram_limit_mb_map={bus}=6000", args)
            self.assertIn(f"vram_limit_mb_map={bus}=6016",
                          gp102_session.parameters(rows, "580.178.04", root))
            (card / "subsystem_vendor").write_text("0x1043")
            (card / "subsystem_device").write_text("0x854a")
            args = gp102_session.parameters(rows, "580.196.07", root)
            (card / "device").write_text("0x2182")
            with self.assertRaises(RuntimeError):
                gp102_session.parameters(rows, "580.196.07", root)
        self.assertIn("vram_limit_mb_map=test-slot=6016", args)
        self.assertFalse(any("boost" in x for x in args))
        self.assertNotIn(
            "vram_limit", str(gp102_session.parameters({"a": "0x1b06"}, "580.178.04"))
        )
        self.assertTrue(gp102.select([{"GPU": "GTX 1060 6GB"}]))
        self.assertFalse(gp102.select([{"GPU": "GTX 1060 3GB"}]))
        self.assertNotEqual(gp102.HASH106, gp102.FW_HASH)

    def test_group_noop(self):
        info = dict(
            self.info,
            fingerprint="t",
            legacy=False,
            managed=[],
            boot="nvidia",
            app=False,
            mining=False,
        )
        with (
            patch.object(fleet, "read", return_value=None),
            patch.object(o, "inventory", return_value=info),
            patch.object(fleet, "autostart") as auto,
        ):
            self.assertIn(
                "Saved",
                o.execute(
                    dict(
                        task="apply",
                        boot="nvidia",
                        app=False,
                        mining=False,
                        fingerprint="t",
                    )
                ),
            )
            auto.assert_not_called()
