"""Synthetic device inventory, driver selection and recovery."""

import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fleet
import releases
from test_workflows import Isolated, mapping


class AdapterTests(Isolated):
    def test_identity_mapping_and_duplicate_rows(self):
        import drivers
        import optimizer as opt

        rows = [
            {"PCI": "0000:01:00.0", "Driver": "nvidia"},
            {"PCI": "0000:02:00.0", "Driver": "amdgpu"},
        ]
        fields = {
            "device": "0x73bf",
            "vendor": "0x1002",
            "subsystem_vendor": "0x1234",
            "subsystem_device": "0xabcd",
            "vbios_version": "synthetic",
        }

        def output(tool, *args, **kwargs):
            if tool == "nvidia-smi":
                return "invalid\n00000000:01:00.0, 0x218210de, 0xABCD1234, Test GPU, 1, 2"
            return "02:00.0 Test: Radeon (rev 01)"

        with (
            patch.object(opt, "os", SimpleNamespace(name="posix")),
            patch.object(drivers, "read", side_effect=lambda p: fields[p.name]),
            patch.object(drivers, "run", side_effect=output),
            patch.object(drivers, "bindings", return_value=rows),
            patch("shutil.which", return_value="demo"),
        ):
            left, right = opt.cards()
            self.assertEqual(
                (left["vendor"], left["code"], left["sub"]), ("10de", "2182", "1234:abcd")
            )
            self.assertEqual(
                (right["vendor"], right["name"], right["vbios"]),
                ("1002", "Radeon", "synthetic"),
            )
            rows.append(rows[0])
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                opt.inventory()

    def test_registry_fallback_skips_duplicate_adapter(self):
        import optimizer as opt

        reg = MagicMock()
        reg.QueryInfoKey.return_value = (0, 3)
        reg.EnumValue.side_effect = [("", None), ("", "demo"), ("", "demo")]
        values = {
            "MatchingDeviceId": r"PCI\VEN_1002&DEV_73BF&SUBSYS_ABCD1234",
            "DriverDesc": "Fixture",
            "DriverVersion": "5",
        }
        reg.QueryValueEx.side_effect = lambda key, name: (values[name], 1)
        with (
            patch.dict(sys.modules, {"winreg": reg}),
            patch.object(opt, "os", SimpleNamespace(name="nt")),
            patch("shutil.which", return_value=None),
        ):
            cards = opt.cards()
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["sub"], "1234:abcd")

    def test_stable_inventory_and_partial_settings(self):
        import drivers
        import gp102
        import optimizer as opt

        demo = opt.card("0000:02:00.0", "10de", "2182", "", "Test", "demo")
        with (
            patch.object(opt, "cards", return_value=[demo]),
            patch.object(drivers, "bindings", return_value=[]),
            patch.object(drivers, "guards", return_value=["nvdriver-pr184-tu116"]),
            patch.object(drivers, "MARKER", self.home / "marker"),
            patch.object(gp102, "OBJ", self.home / "missing"),
            patch.object(opt, "app_path", return_value=self.home / "gui"),
            patch.object(fleet, "autopath", return_value=self.home / "auto"),
            patch.object(opt, "app_start") as app,
            patch.object(fleet, "autostart") as auto,
        ):
            info = mapping(opt.send(None, "read"))
            self.assertEqual(info["managed"], [demo["bus"]])
            self.assertEqual(info["fingerprint"], opt.inventory()["fingerprint"])
            with self.assertRaisesRegex(RuntimeError, "partially"):
                opt.send(None, "apply", info, app=True, mining=True, boot=info["boot"])
            app.assert_called_once_with(True)
            auto.assert_called_once_with(True)
            (self.home / "gui").touch()
            with self.assertRaisesRegex(ValueError, "changed"):
                opt.send(None, "apply", info, app=True, mining=False, boot=info["boot"])

    def test_legacy_cannot_raise_cutoff(self):
        import optimizer as opt

        info = dict(
            group={},
            managed=[],
            fingerprint="x",
            boot="nvidia",
            app=False,
            mining=False,
            legacy=True,
            temp=72,
        )
        request = dict(task="apply", fingerprint="x", app=False, mining=False, boot="nvidia")
        with (
            patch.object(opt, "inventory", return_value=info) as inventory,
            patch.object(opt, "legacy_temp") as cutoff,
        ):
            for value in (59, 73, True, None):
                with self.assertRaises(ValueError):
                    opt.execute(dict(request, temp=value))
            cutoff.assert_not_called()
            inventory.side_effect = [info, dict(info, temp=66)]
            self.assertIn("unchanged", opt.execute(dict(request, temp=66)))
            cutoff.assert_called_once_with(72, 66)

    def test_tool_integrity_before_publication(self):
        import optimizer as opt

        file = self.home / "tool"
        file.write_bytes(b"sample")
        asset = dict(
            sha="sha256:" + opt.filehash(file),
            size=6,
            url="https://github.com/demo/demo/releases/download/1/tool",
            name="tool",
        )
        with (
            patch.dict(opt.MODELS["assets"], {"demo-Linux": asset}),
            patch.object(releases, "fetch") as fetch,
        ):
            for payload in [b"sample", b"broken", b"toolong"]:
                source = io.BytesIO(payload)
                fetch.return_value = MagicMock()
                fetch.return_value.__enter__.return_value = MagicMock(
                    url=asset["url"], read=source.read
                )
                if payload == b"sample":
                    dest = Path(opt.portable("demo", "Linux", True))
                    self.assertEqual(dest.read_bytes(), payload)
                else:
                    with self.assertRaises(ValueError):
                        opt.portable("demo", "Linux", True)
            self.assertEqual(
                next((self.home / "gpu-tools").rglob("tool")).read_bytes(), b"sample"
            )

    def test_driver_query_and_tool_errors(self):
        import drivers

        with (
            patch.object(drivers.platform, "system", return_value="Windows"),
            patch("shutil.which", return_value="mock"),
            patch.object(releases, "system_tool", return_value="mock"),
            patch.object(drivers.sp, "run") as run,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = "one\ntwo\n"
            self.assertEqual(fleet.action("driver-status")["NVIDIA"], ["one", "two"])
            self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
            run.return_value.returncode = 1
            run.return_value.stderr = "failure"
            with self.assertRaisesRegex(RuntimeError, "failure"):
                drivers.status()
            with self.assertRaisesRegex(ValueError, "Linux only"):
                drivers.action("driver-install")
            with self.assertRaises(ValueError):
                drivers.run("nice", "-n", "9", "wrong")

    def test_pascal_mixed_devices_and_versions(self):
        import gp102

        rows = [{"GPU": "GTX 1060 6GB"}]
        with patch.object(gp102, "BASE", self.home):
            self.assertEqual(gp102.directory(rows), self.home / "gp106")
            self.assertFalse(gp102.ready(MagicMock(), rows))
        with self.assertRaisesRegex(ValueError, "sole NVIDIA"):
            gp102.check_userspace(rows + [{"GPU": "GTX 1660 Ti"}], MagicMock())
        with self.assertRaisesRegex(ValueError, "fallback"):
            gp102.check_userspace(rows, MagicMock(return_value="wrong"))
        with self.assertRaisesRegex(ValueError, "differ"):
            gp102.check_userspace(rows, MagicMock(side_effect=[gp102.VERSION, "other"]))
        gp102.check_userspace(rows, MagicMock(return_value="580.196.07"))

    def test_atomic_driver_copy_and_failed_hash(self):
        import nvguard

        source = self.home / "test-src"
        dest = self.home / "test-dest"
        source.write_bytes(b"new")
        dest.write_bytes(b"old")

        def corrupt(*args):
            args[-1].write_bytes(b"broken")

        with self.assertRaisesRegex(RuntimeError, "Copy failed"):
            nvguard.install(source, dest, corrupt)
        self.assertEqual(dest.read_bytes(), b"old")

        def simulate(*args):
            if args[2] == "install":
                args[-1].write_bytes(args[-2].read_bytes())
            else:
                args[-2].replace(args[-1])

        nvguard.install(source, dest, simulate)
        self.assertEqual(dest.read_bytes(), b"new")
        run = MagicMock()
        nvguard.install(source, dest, run)
        run.assert_not_called()


@unittest.skipUnless(sys.platform.startswith("linux"), "Synthetic Linux driver layout")
class Recovery(Isolated):
    def setUp(self):
        super().setUp()
        import gp102_session as session

        self.session = session
        self.bus = "0000:01:00.0"
        self.rows = {self.bus: "0x1b06"}

        def inside(first, *rest):
            dest = self.home / str(first).lstrip("/")
            dest = dest.joinpath(*rest)
            if not dest.resolve().is_relative_to(self.home):
                raise AssertionError("escaped fixture")
            return dest

        self.root = inside
        self.pci = inside("/sys/bus/pci/devices")
        self.card = self.pci / self.bus
        self.fw = inside("/sys/firmware")
        self.stock = inside("/sys/module/nvidia")
        self.alt = inside("/sys/module/nvidia_rs")
        self.stock.mkdir(parents=True)
        (self.card / "power").mkdir(parents=True)
        (self.card / "driver").symlink_to(self.stock, target_is_directory=True)
        (self.card / "power/control").write_text("auto\n")
        (self.card / "driver_override").write_text("\n")
        (self.stock / "version").write_text("580.178.04")
        self.fw.write_text("")
        inside("/run").mkdir()
        inside("/proc").mkdir()
        inside("/proc/fb").write_text("")
        inside("/dev").mkdir()
        inside("/dev/nvidia0").touch()
        self.enterContext(
            patch.multiple(
                session, PCI=self.pci, FW=self.fw, HERE=inside("/fixture"), Path=inside
            )
        )
        self.enterContext(
            patch.object(
                session,
                "open",
                side_effect=lambda name, mode: self.enterContext(inside(name).open(mode)),
                create=True,
            )
        )
        self.enterContext(patch("fcntl.flock"))
        self.enterContext(
            patch.object(
                session, "active", side_effect=lambda unit: unit == "nvidia-persistenced"
            )
        )
        self.enterContext(patch.object(session, "cards", return_value=self.rows))
        self.enterContext(patch.object(Path, "is_char_device", return_value=True))
        self.enterContext(
            patch(
                "subprocess.check_output",
                side_effect=lambda a, **_kw: "580.178.04" if "modinfo" in a[0] else "65",
            )
        )
        self.commands = self.enterContext(patch("subprocess.run", side_effect=self.simulate))
        self.busy = False
        self.fail_restore = False

    def simulate(self, args, **kwargs):
        tool = Path(args[0]).name
        if tool == "fuser":
            return SimpleNamespace(returncode=0 if self.busy else 1)
        if tool == "insmod":
            self.alt.mkdir()
            (self.card / "driver").unlink()
            (self.card / "driver").symlink_to(self.alt)
        if tool == "python3":
            raise RuntimeError("fixture worker failed")
        if tool == "modprobe":
            (self.card / "driver").unlink()
            (self.card / "driver").symlink_to(self.stock)
        if tool == "nvidia-smi" and self.fail_restore:
            raise OSError("limit refused")
        return SimpleNamespace(returncode=0)

    def check_restored(self):
        self.assertEqual((self.card / "driver").resolve(), self.stock)
        self.assertEqual((self.card / "power/control").read_text(), "auto\n")
        self.assertFalse((self.card / "driver_override").read_text().strip())
        self.assertFalse(self.fw.read_text().strip())
        self.assertFalse(self.root("/run/modprobe.d/mining-gp102.conf").exists())
        self.assertEqual(
            self.commands.call_args.args[0],
            ("/usr/bin/systemctl", "start", "nvidia-persistenced"),
        )

    def test_worker_failure_restores_driver(self):
        with self.assertRaisesRegex(RuntimeError, "worker failed"):
            self.session.switch(1000, "fixture", "synthetic")
        self.check_restored()
        self.assertIn(
            ("/usr/bin/nvidia-smi", "-i", self.bus, "-pl", "65"),
            [c.args[0] for c in self.commands.call_args_list],
        )
        self.assertEqual((self.alt / "unbind").read_text().strip(), self.bus)

    def test_busy_device_never_loads_module(self):
        self.busy = True
        with self.assertRaisesRegex(RuntimeError, "GPU busy"):
            self.session.switch(1000, "fixture", "synthetic")
        self.assertFalse(self.alt.exists())
        self.check_restored()

    def test_restore_failure_still_restarts_daemon(self):
        self.fail_restore = True
        with self.assertRaisesRegex(RuntimeError, "recovery.*limit refused"):
            self.session.switch(1000, "fixture", "synthetic")
        self.check_restored()

    def test_kernel_policy_refusal_precedes_switch(self):
        target = self.root("/sys/kernel/security/lockdown")
        target.parent.mkdir(parents=True)
        target.write_text("none [integrity]")
        with self.assertRaisesRegex(RuntimeError, "lockdown"):
            self.session.switch(1000, "fixture", "synthetic")
        self.commands.assert_not_called()
        self.assertFalse(self.alt.exists())

    def test_framebuffer_restored_after_failure(self):
        self.root("/proc/fb").write_text("0 nvidia-drmdrmfb")
        vt = self.root("/sys/class/vtconsole/vtcon1")
        vt.mkdir(parents=True)
        (vt / "bind").write_text("1")
        (vt / "name").write_text("frame buffer")
        with self.assertRaisesRegex(RuntimeError, "worker failed"):
            self.session.switch(1000, "fixture", "synthetic")
        self.assertEqual((vt / "bind").read_text(), "1\n")
        self.check_restored()

    def test_no_daemon_and_unbound_adapter(self):
        self.enterContext(patch.object(self.session, "active", return_value=False))

        def unbound(args, **kwargs):
            result = self.simulate(args, **kwargs)
            if args[0] == "/usr/sbin/insmod":
                (self.card / "driver").unlink()
            if args[0] == "/usr/sbin/rmmod" and args[1] == "nvidia_rs":
                (self.card / "driver").symlink_to(self.stock)
            return result

        self.commands.side_effect = unbound
        with self.assertRaisesRegex(RuntimeError, "unbound"):
            self.session.switch(1000, "fixture", "synthetic")
        self.assertNotIn(
            "/usr/bin/systemctl", [x.args[0][0] for x in self.commands.call_args_list]
        )

    def test_signed_kernel_required(self):
        sig = self.root("/sys/module/module/parameters/sig_enforce")
        sig.parent.mkdir(parents=True)
        sig.write_text("Y")
        with self.assertRaisesRegex(RuntimeError, "Signed module"):
            self.session.check_idle(self.rows)
        self.commands.assert_not_called()
