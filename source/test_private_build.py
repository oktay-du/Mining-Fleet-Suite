"""Offline regression tests with synthetic values and no device or pool access."""

import contextlib
import io
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import check_build314
import dashboard
import devices
import fleet
import gpu_panel
import runtime314
import status_board
import suite_link

MARK = "SYNTHETIC_7612"


class PrivateBuild(unittest.TestCase):
    def test_patch_level_is_mandatory(self):
        with (
            patch("sysconfig.get_platform", return_value="win-amd64"),
            patch("sysconfig.get_config_var", return_value=0),
            patch.object(
                runtime314,
                "state",
                return_value={
                    "version": "3.14.10",
                    "implementation": "cpython",
                    "bits": 64,
                    "gil": True,
                    "jitAvailable": True,
                    "jitEnabled": True,
                },
            ),
            self.assertRaises(ValueError),
        ):
            runtime314.require_target()

    def test_shared_inventory_cannot_select_an_executable(self):
        chosen = Path("tools with spaces/Scripts/python.exe")
        packages = {"demo": "1"}
        other = {"executable": "untrusted.exe", "packages": packages}
        valid = {"executable": str(chosen), "packages": packages}
        catalog = {
            "environments": [other, {}, None, valid],
            "sharedSetupV1Paths": ["demo/" + "A" * 64, "other/" + "F" * 64],
        }
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.assertEqual(
                check_build314.check(packages, packages, catalog, chosen), "matched"
            )
            for entries in [[other], [valid, valid], [dict(valid, packages={})]]:
                with self.assertRaises(ValueError):
                    check_build314.check(packages, packages, {"environments": entries}, chosen)

    def test_diagnostics_and_export(self):
        view = MagicMock()
        view.journal = status_board.History()
        for value in [
            "Authorization: Bearer " + MARK,
            "api_key=" + MARK,
            "cpu_login=" + MARK,
            "stratum+tcp://name:" + MARK + "@fixture.invalid",
            "C:\\Users\\" + MARK + "\\app",
            "user --password '" + MARK + " two words'",
        ]:
            dashboard.App.record(view, [("fixture", value)])
            self.assertNotIn(MARK, view.journal.text())
            self.assertNotIn(MARK, view.log.insert.call_args.args[1])
            self.assertNotIn(MARK, fleet.runner_message(value))
        view.gpu = {"name": "token=" + MARK}
        view.info = {"os": "fixture"}
        view.selected_keys = []
        gpu_panel.Optimizer.copy(view)
        self.assertNotIn(MARK, view.clipboard_append.call_args.args[0])
        view.card = {"name": "token=" + MARK}
        with patch("vbios.identity", return_value="fixture"):
            gpu_panel.BiosView.copy(view)
        self.assertNotIn(MARK, view.clipboard_append.call_args.args[0])
        self.assertIn("A:3 R:1", fleet.runner_message("A:3 R:1 " + MARK))

    def test_failed_service_is_local_and_private(self):
        with (
            patch.object(suite_link, "prefs", return_value={"ai": True}),
            patch("http.client.HTTPConnection") as connection,
        ):
            connection.return_value.request.side_effect = OSError("token=" + MARK)
            with self.assertRaisesRegex(ValueError, "18092") as error:
                suite_link.model("model-list")
            self.assertNotIn(MARK, str(error.exception))
            connection.assert_called_once_with("127.0.0.1", 18092, timeout=3)
            connection.return_value.close.assert_called_once()

    def test_cli_errors_do_not_echo_secret(self):
        with (
            patch("sys.argv", ["fixture", "--cli", "commands"]),
            patch.object(suite_link.Session, "run", side_effect=ValueError("token=" + MARK)),
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.suppress(SystemExit),
        ):
            suite_link.main(["capabilities"])
        response = json.loads(output.getvalue())
        self.assertFalse(response["ok"])
        self.assertNotIn(MARK, response["error"])

    def test_shutdown_during_six_concurrent_reads(self):
        polls = status_board.Poller("local")
        entered = threading.Barrier(status_board.LIMIT + 1)
        released = threading.Event()

        def waiting():
            entered.wait(timeout=10)
            released.wait(timeout=10)
            return "fixture"

        try:
            for i in range(status_board.LIMIT):
                polls.read(str(i), "fixture" + str(i), waiting, MagicMock())
            entered.wait(timeout=10)
            threads = list(polls.threads)
            self.assertEqual(len(threads), status_board.LIMIT)
            polls.cancel()
            polls.close()
        finally:
            released.set()
            polls.close()
        for thread in threads:
            thread.join(10)
            self.assertFalse(thread.is_alive())
        self.assertTrue(polls.answers.empty())
        self.assertFalse(polls.readers or polls.running or polls.waiting)

    def test_cancel_during_process_creation(self):
        token = devices.QueryToken()
        child = MagicMock()
        child.kill.side_effect = OSError("already exited")
        child.communicate.return_value = ("", "")

        def enter():
            token.set()
            return child

        with (
            patch.object(devices.sp, "Popen") as start,
            patch.object(fleet.releases, "clean_environment", return_value={}),
        ):
            start.return_value.__enter__.side_effect = enter
            with self.assertRaises(InterruptedError):
                token.capture(["fake tool with spaces.exe", "argument with spaces"], 1)
            self.assertFalse(token.children)
            start.return_value.__exit__.assert_called_once()
