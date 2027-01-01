import json
import unittest
from unittest.mock import patch

import runtime314 as runtime
import suite_link


def example():
    shared = {"exe": r"C:\Private\python.exe", "sha256": "a" * 64}
    other = {**shared, "cfg_sha256": "b" * 64}
    return {
        "schema": 3,
        "python": "3.14.11",
        "gil": True,
        "jit": True,
        "base": {**shared, "dll_sha256": runtime.DLL_PIN},
        "ai": {**other, "torch": "2.17.0.dev20261228+cu135", "cuda": "13.5"},
        "training": {
            **other,
            "torch": "2.14.1+cu132",
            "cuda": "13.2",
            "unsloth": "2026.12.17",
            "unsloth_zoo": "2026.12.14",
        },
    }


class SharedSetup(unittest.TestCase):
    def test_strict(self):
        doc = example()
        raw = json.dumps(doc)
        for bad in (
            raw[:-1] + ',"schema":3}',
            raw.replace('"gil": true', '"gil": 1'),
            raw.replace('"jit": true', '"jit": false'),
            raw.replace("13.2", "13.5"),
            raw.replace("a" * 64, "A" * 64),
            raw.replace(runtime.DLL_PIN, "0" * 64),
            raw.replace("Private", ".."),
            raw.replace("Private", "Private:stream"),
            json.dumps(dict(doc, extra=False)),
            json.dumps(dict(doc, ai=None)),
            "[]",
        ):
            with self.assertRaises(ValueError):
                runtime.base_profile(bad)

    def test_approval_is_separate_from_running(self):
        doc = example()
        for active in (True, False):
            with (
                patch.object(runtime, "machine_value", return_value=json.dumps(doc)),
                patch.object(runtime, "check_base", return_value=active) as check,
                patch.object(suite_link.fleet, "read", return_value={}),
            ):
                result = suite_link.Session().run("capabilities", {}, True)
                check.assert_called_once_with(doc["base"])
                self.assertNotIn("Private", json.dumps(result))
                self.assertEqual(
                    result["sharedSetupV3"],
                    dict(
                        schema=3,
                        appId="mining-fleet",
                        roles=["base"],
                        approval="approved",
                        verified=active,
                    ),
                )

    def test_missing_and_invalid(self):
        for error, expected in (
            (PermissionError, "invalid"),
            (FileNotFoundError, "missing"),
            (NotImplementedError, "unsupported"),
        ):
            with patch.object(runtime, "machine_value", side_effect=error):
                status = runtime.shared_setup()
                self.assertEqual(status["approval"], expected)
                self.assertFalse(status["verified"])


class Revision(unittest.TestCase):
    def test_revision_and_payload(self):
        import runpy
        import sys
        from pathlib import Path

        with patch.object(sys, "path", sys.path.copy()):
            module = runpy.run_path(str(Path(__file__).parent / "packaging/sharedsetup.py"))
        check = module["validate_revision"]
        app = json.loads(module["V3_PROFILE"].read_bytes())
        original = json.loads(module["LEGACY_PROFILE"].read_bytes())
        self.assertEqual(app, dict(original, BuildRevision=1))
        previous = dict(
            appVersion=app["Version"], appId=app["Id"], buildRevision=1, payloadDigest="a" * 64
        )
        check(app)
        check(app, previous, "A" * 64)
        check(dict(app, BuildRevision=2), previous, "b" * 64)
        with self.assertRaises(ValueError):
            check(app, previous, "b" * 64)
        for bad in (True, False, 0, -1, 1.5, "1", None):
            with self.assertRaises(ValueError):
                check(dict(app, BuildRevision=bad))
        with self.assertRaises(ValueError):
            check(app, dict(previous, buildRevision=2), "a" * 64)
