"""Public source and localization invariants. These tests never connect to pools."""

import ast
import json
import re
import unittest
from collections import Counter
from pathlib import Path
from string import Formatter
from unittest.mock import patch

import devices
import fleet
import i18n
import suite_link


def fields(text):
    return Counter(k for _, k, _, _ in Formatter().parse(text) if k is not None)


class PublicTests(unittest.TestCase):
    def test_translations(self):
        keys = set()
        for path in Path(__file__).parent.glob("*.py"):
            for n in ast.walk(ast.parse(path.read_text("utf-8-sig"))):
                if (
                    isinstance(n, ast.Call)
                    and getattr(n.func, "id", "") == "tr"
                    and isinstance(n.args[0], ast.Constant)
                ):
                    keys.add(n.args[0].value)
        for p in json.loads((fleet.ROOT / "gpu_projects.json").read_text("utf-8")):
            keys.add(p["tip"])
        catalog = i18n.load("de")
        self.assertFalse(keys - catalog.keys())
        for lang in ("de", "tr", "ar"):
            self.assertIn(f"locale-{lang}.json", devices.PACKAGE)
            translated = i18n.load(lang)
            self.assertEqual(set(catalog), set(translated))
            for key, value in translated.items():
                self.assertTrue(value.strip(), key)
                self.assertEqual(fields(key), fields(value), (lang, key))

    def test_defaults(self):
        with patch.object(fleet, "read", return_value={}):
            self.assertEqual(i18n.language(), "en")
            self.assertFalse(suite_link.prefs()["mcp_ai"])
            self.assertFalse(suite_link.prefs()["ai"])
        with self.assertRaises(ValueError):
            suite_link.save_pref("language", "../config")
        self.assertEqual(i18n.load("../../private"), {})

    def test_example(self):
        data = dict(fleet.EXAMPLE, threads=1, worker="example")
        self.assertEqual(data["account"], "REPLACE_ME")
        self.assertEqual(data["opca_address"], "")
        for role in ("cpu", "gpu"):
            self.assertEqual(fleet.login(fleet.validate(data), role), "REPLACE_ME.example")
            self.assertEqual(data[role + "_login"], "{account}.{worker}")
            self.assertRegex(data[role + "_pool"], r"^(rx|quantus)\.unmineable\.com:3333$")
            changed = {**data, role + "_pool": "example.net:3333"}
            with self.assertRaises(ValueError):
                fleet.validate(changed)
            fleet.validate({**changed, "account": "example"})
            fleet.validate({**changed, role + "_login": "custom.{worker}"})

    def test_public_files(self):
        # Check only versioned release inputs, never read local settings or actual system logs.
        bad = re.compile(
            r"(?i)-----BEGIN (?:\w+ )?PRIVATE KEY-----|(?:https?|socks5)://[^/\s:@]+:[^/\s]+@|(?:gh[pousr]_|github_pat_)[\w-]{24,}|(?:sk-|Bearer )[\w-]{25,}|(?:[A-Z]:[\\/]+Users[\\/]+(?!Public\b))|(?:\b192\.168\.\d+\.\d+\b)|\b(?:Pa|Ps|4|8)[1-9A-HJ-NP-Za-km-z]{93,105}\b"
        )
        for item in devices.PACKAGE:
            text = (fleet.ROOT / item).read_text("utf-8-sig")
            self.assertFalse(bad.search(text), item)
