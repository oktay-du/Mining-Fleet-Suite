"""Offline scheduler, view and cancellation contract. No network or device enumeration."""

import os
import sys
import threading
import tkinter as tk
from unittest import skipUnless
from unittest.mock import MagicMock, patch

import dashboard
import devices
import fleet
import status_board as board
from test_workflows import Isolated

OK = dict(pause="off", autostart=False, host="demo")
LOCAL = dashboard.LOCAL


class Schedule(Isolated):
    def setUp(self):
        super().setUp()
        self.now = 0
        self.polls = board.Poller(LOCAL, lambda: self.now)
        self.addCleanup(self.polls.close)
        self.enterContext(patch.object(fleet, "status", return_value=OK))

    def collect(self, n):
        # Wait for completion messages, never depend on observed elapsed time.
        data = [self.polls.answers.get(timeout=10) for _ in range(n)]
        for entry in data:
            self.polls.answers.put_nowait(entry)
        return self.polls.drain()

    def test_slow_and_unexpected_failure_release_slots(self):
        gate = threading.Event()

        def remote(host, *args, **kwargs):
            if host == "slow":
                gate.wait(15)
            if host == "broken":
                raise Exception("sensitive adapter details")
            return OK

        with patch.object(devices, "remote", side_effect=remote):
            try:
                self.polls.refresh({"slow": {}, "broken": {}, "fast": {}})
                batch, _ = self.collect(3)
                self.assertEqual(batch["broken"], {"error": "Status adapter failed"})
                self.assertEqual(batch["fast"], OK)
                self.assertEqual(set(self.polls.running), {"slow"})
            finally:
                gate.set()
            self.assertEqual(self.collect(1)[0]["slow"], OK)
            self.assertFalse(self.polls.running)
            self.assertTrue(all(thread.is_alive() for thread in self.polls.threads))

    def test_independent_failures_duplicate_and_backoff(self):
        def remote(host, *args, **kwargs):
            if host == "offline":
                raise OSError(host)
            if host == "bad":
                return []
            return OK

        regs = {k: {} for k in ("ok", "offline", "bad")}
        with patch.object(devices, "remote", side_effect=remote) as request:
            for _ in range(3):
                self.polls.refresh(regs)
            self.assertEqual(len(self.polls.running), 4)
            batch, _ = self.collect(4)
            self.assertEqual(batch["offline"], {"error": "offline"})
            self.assertEqual(batch["ok"], OK)
            self.assertIn("error", batch["bad"])
            self.assertEqual(request.call_count, 3)
            self.polls.refresh(regs)
            self.assertEqual(set(self.collect(2)[0]), {LOCAL, "ok"})
            self.now = 16
            self.polls.refresh(regs)
            self.assertEqual(len(self.collect(4)[0]), 4)

    def test_switch_during_read_excludes_same_target(self):
        gate = threading.Event()
        entered = threading.Event()

        def first():
            entered.set()
            gate.wait(10)
            return "old"

        p = self.polls
        try:
            p.read("a", "alice@lab", first, MagicMock())
            self.assertTrue(entered.wait(10))
            p.cancel()
            done = MagicMock()
            p.read("a", "bob@LAB", lambda: "new", done)
            p.read("b", "bob@LAB", lambda: "duplicate", done)
            self.assertEqual(len(p.running), 1)
            gate.set()
            self.assertEqual(self.collect(1), ({}, []))
            _, callbacks = self.collect(1)
            self.assertEqual([c[2] for c in callbacks], ["new", "new"])
        finally:
            gate.set()

    def test_return_to_previous_profile_and_missing_extension(self):
        p = self.polls
        p.read("one", "a", lambda: "old", MagicMock())
        p.read("one", "b", lambda: "other", MagicMock())
        p.read("one", "a", lambda: "new", MagicMock())
        self.assertEqual(self.collect(2), ({}, []))
        self.assertEqual(self.collect(1)[1][0][2], "new")
        p.read("one", "a", MagicMock(side_effect=ImportError("missing plugin")), MagicMock())
        self.assertEqual(self.collect(1)[1][0][3], "missing plugin")
        p.read("one", "a", lambda: "fallback", MagicMock())
        self.assertEqual(self.collect(1)[1][0][2], "fallback")

    def test_pool_limit_and_shutdown(self):
        p = self.polls
        with patch.object(devices, "remote", return_value=OK):
            p.refresh({str(i): {} for i in range(50)})
            self.assertEqual(len(p.running), board.LIMIT)
            self.assertEqual(len(p.waiting), 51 - board.LIMIT)
            self.collect(board.LIMIT)
            threads = list(p.threads)
            p.close()
            for thread in threads:
                thread.join(10)
                self.assertFalse(thread.is_alive())
            self.assertFalse(p.running or p.waiting or p.readers)
            self.assertFalse(p.drain()[0])

    def test_active_transport_cancel_and_timeout(self):
        token = devices.QueryToken()
        with patch.object(devices.sp, "Popen") as launch:
            child = launch.return_value.__enter__.return_value
            child.communicate.side_effect = [devices.sp.TimeoutExpired("fake", 1), ("", "")]
            with self.assertRaises(devices.sp.TimeoutExpired):
                token.capture(["fake"], 1)
            child.kill.assert_called_once()
            child.communicate.side_effect = lambda **kw: token.set() or ("", "")
            with self.assertRaises(InterruptedError):
                token.capture(["fake"], 1)
            self.assertEqual(child.kill.call_count, 2)
            self.assertFalse(token.children)

    def test_history_rollback_and_index(self):
        log = board.History()
        log.commit((str(i % 2), str(i)) for i in range(401))
        self.assertEqual(len(log.text().splitlines()), 300)
        self.assertEqual(len(log.text("1").splitlines()), 150)
        before = log.snapshot
        with self.assertRaises(ValueError):
            log.commit([("1", "ok"), ("bad",)])
        self.assertIs(log.snapshot, before)
        log.commit([("2", "ü" * 4096)])
        self.assertEqual(log.text("2"), "ü" * 2048)

    def test_generation_changes(self):
        old = board.signature()
        fleet.save("config.json", {"worker": "different"})
        self.assertNotEqual(old, board.signature())
        with self.assertRaises(ValueError):
            devices.remote("lab", "install", registered={})

    @skipUnless(sys.platform == "linux" and os.getenv("DISPLAY"), "Tk display required")
    def test_table_batches_cancel_and_close(self):
        root = tk.Tk()
        root.withdraw()
        with (
            patch.object(dashboard.App, "tick"),
            patch.object(devices, "nearby", return_value=[]),
        ):
            app = dashboard.App(root)
        try:
            with patch.object(app.polls, "refresh"):
                regs = {f"lab{i}": devices.target(f"lab{i}", "Linux") for i in range(150)}
                fleet.save("devices.json", regs)
                app.refresh()
                app.accept({LOCAL: OK, "lab0": OK, "lab1": {"error": "offline"}})
                app.render()
                self.assertEqual(len(app.table.get_children()), board.PAGE)
                self.assertIn("old", app.table.item("lab1", "tags"))
                with patch.object(app.table, "item", wraps=app.table.item) as update:
                    app.render()
                    update.assert_not_called()
                    app.accept({"lab0": dict(OK, worker="different")})
                    app.render()
                    self.assertEqual(update.call_count, 1)
                app.turn(1)
                self.assertFalse(app.table.exists(LOCAL))
                app.turn(-1)
                self.assertTrue(app.table.exists(LOCAL))
                app.accept({"lab1": dict(OK, node={"online": True})})
                self.assertIn("error", app.info["lab1"])
                app.cancel_queries()
                self.assertIn("old", app.table.item("lab0", "tags"))
                fleet.save("devices.json", {})
                app.refresh()
                self.assertEqual(tuple(app.table.get_children()), (LOCAL,))
                self.assertNotIn("lab0", app.info)
                app.write("x\n" * 1400)
                self.assertLessEqual(len(app.log.get("1.0", "end-1c").splitlines()), 300)
        finally:
            for job in root.tk.splitlist(root.tk.call("after", "info")):
                root.after_cancel(job)
            app.close()
        self.assertTrue(app.polls.stop.is_set())
