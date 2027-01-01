import tempfile
import unittest
from pathlib import Path

import vbios


class VbiosTests(unittest.TestCase):
    card = dict(vendor="1002", code="6fdf", sub="1002:0b31", vbios="xxx-xxx-xxx")

    def test_unknown_device_and_mobile(self):
        c = dict(self.card, sub="0000:0000")
        self.assertNotIn("MODBIOS · Hynix, unverified", vbios.links(c))
        self.assertIn("TechPowerUp · Catalog", vbios.links(dict(c, mobile=True)))

    def test_memory_and_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "demo.rom"
            p.write_bytes(
                b"\x55\xaa"
                + bytes(64)
                + b"PCIR\x02\x10\xdf\x6f"
                + bytes(32)
                + b"015.050.002.001.000000 K4G80325FB "
                + bytes(512)
            )
            rom = vbios.inspect_rom(p)
            self.assertIn("memory chip", vbios.compare(self.card, rom))
            self.assertIn("PCI", vbios.compare(dict(self.card, code="67df"), rom))
            p.write_bytes(p.read_bytes().replace(b"K4G80325FB", b"H5GC8H24MJR"))
            rom = vbios.inspect_rom(p)
            self.assertIn("unknown", vbios.compare(self.card, rom).lower())
            self.assertIn("Wrong board", vbios.compare(self.card, dict(rom, sub="1002:0b32")))
            self.assertIn("unverified", vbios.compare(self.card, dict(rom, sub="1002:0b31")))
            p.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                vbios.inspect_rom(p)

    def test_no_remote_values_in_urls(self):
        for url in vbios.links(dict(self.card, name="private-pc", vbios="private-pc")).values():
            self.assertTrue(url.startswith("https://"))
            self.assertNotIn("private-pc", url)
