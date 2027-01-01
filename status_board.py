"""Read-only fleet scheduling. Only the Tk thread owns Poller state and History."""

import queue
import threading
import time
from collections import deque
from functools import partial
from itertools import chain
from typing import Any

import devices
import fleet

LIMIT = 6
PAGE = 48
STALE = 24
ERRORS = (
    ImportError,
    OSError,
    RuntimeError,
    ValueError,
    KeyError,
    TypeError,
    fleet.sp.SubprocessError,
    AttributeError,
    ArithmeticError,
    IndexError,
)


def identity(host):
    # Different logins remain distinct queries, but share the target's single slot.
    return host.rsplit("@", 1)[-1].lower().rstrip(".")


def signature():
    keys = []
    for name in (
        "config.json",
        "control.json",
        "cluster.json",
        "group-cache.json",
        "devices.json",
        "ssh.conf",
    ):
        try:
            stat = (fleet.HOME / name).lstat()
            keys.append((stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except FileNotFoundError:
            keys.append(None)
    return (fleet.HOME, *keys)


def local_status():
    problem = ""
    if fleet.read("cluster.json"):
        try:
            fleet.synchronize()
        except (OSError, ValueError, RuntimeError) as exc:
            problem = fleet.diagnostic(exc)
    return dict(fleet.status(), sync_error=problem)


def probe(host, device):
    data = (
        local_status() if device is None else devices.remote(host, "status", registered=device)
    )
    if (
        not isinstance(data, dict)
        or data.get("pause") not in ("manual", "off", "boot")
        or type(data.get("autostart")) is not bool
    ):
        raise ValueError("Invalid device status")
    return data


def worker(jobs, answers, stop, publish):
    # No reference to Tk or callbacks here, even while waiting for a transport timeout.
    while not stop.is_set():
        job = jobs.get()
        if job is None:
            return
        token, host, fn = job
        del job
        if stop.is_set():
            return
        context = devices.query_token.set(token)
        try:
            value, error = (None, None) if token.is_set() else (fn(), None)
        except ERRORS as exc:
            value, error = None, fleet.diagnostic(exc)[:600] or type(exc).__name__
        except Exception:
            # An unexpected adapter failure must release its slot. Never forward
            # arbitrary adapter text to the dashboard.
            value, error = None, "Status adapter failed"
        finally:
            devices.query_token.reset(context)
        with publish:
            if not stop.is_set():
                answers.put_nowait((token, host, value, error))
        del fn, value, token


class Poller:
    """At most LIMIT tasks in transit, including completions not yet consumed."""

    def __init__(self, local, clock=time.monotonic):
        self.local, self.clock = local, clock
        self.stop = threading.Event()
        self.publish = threading.Lock()
        self.jobs = queue.Queue(LIMIT)
        self.answers = queue.Queue(LIMIT)
        self.threads = []
        self.running: dict[str, tuple] = {}
        self.waiting: dict[str, Any] = {}
        self.readers: dict[str, dict] = {}
        self.failures: dict[str, tuple[int, float]] = {}
        self.token = devices.QueryToken()

    def refresh(self, registrations):
        if self.stop.is_set():
            return
        now = self.clock()
        for host, device in chain(((self.local, None),), registrations.items()):
            active = self.running.get(identity(host))
            if active and active[:3] == (self.token, host, "status"):
                continue
            if self.failures.get(host, (0, 0))[1] <= now:
                self.waiting.setdefault(host, device)
        self.pump()

    def read(self, slot, host, fn, done):
        # Replace the consumer of a superseded settings request. Two panes may
        # consume one in-flight read, never a mutation.
        if self.stop.is_set():
            return
        for key in list(self.readers):
            if key == host:
                continue
            self.readers[key].pop(slot, None)
            if not self.readers[key]:
                del self.readers[key]
                target = identity(key)
                if self.running.get(target) == (self.token, key, "read"):
                    self.running[target] = (self.token, key, "obsolete")
        self.readers.setdefault(host, {})[slot] = (fn, done)
        self.pump()

    def pump(self):
        if self.stop.is_set():
            return
        if len(self.running) >= LIMIT or not (self.waiting or self.readers):
            return
        pending = []
        for host in chain(self.readers, self.waiting):
            if len(self.running) >= LIMIT:
                break
            key = identity(host)
            if key in self.running:
                continue
            if host in self.readers:
                kind = "read"
                fn = next(iter(self.readers[host].values()))[0]
            else:
                kind = "status"
                pending.append(host)
                fn = partial(probe, host, self.waiting[host])
            if len(self.threads) <= len(self.running):
                thread = threading.Thread(
                    target=worker,
                    args=(self.jobs, self.answers, self.stop, self.publish),
                    daemon=True,
                )
                self.threads.append(thread)
                thread.start()
            self.running[key] = (self.token, host, kind)
            self.jobs.put_nowait((self.token, host, fn))

        for host in pending:
            del self.waiting[host]

    def drain(self):
        if self.stop.is_set():
            return {}, []
        batch = {}
        callbacks = []
        for _ in range(LIMIT):
            try:
                token, host, value, error = self.answers.get_nowait()
            except queue.Empty:
                break
            _, _, kind = self.running.pop(identity(host))
            if token.is_set() or kind == "obsolete":
                continue
            if kind == "read":
                for _, done in self.readers.pop(host, {}).values():
                    callbacks.append((token, done, value, error))
                continue
            if error:
                count = min(4, self.failures.get(host, (0, 0))[0] + 1)
                self.failures[host] = (count, self.clock() + 8 * 2**count)
                value = {"error": error}
            else:
                self.failures.pop(host, None)
            batch[host] = value
        self.pump()
        return batch, callbacks

    def cancel(self):
        self.token.set()
        self.token = devices.QueryToken()
        self.waiting.clear()
        self.failures.clear()
        callbacks = [done for group in self.readers.values() for _, done in group.values()]
        self.readers.clear()
        return callbacks

    def close(self):
        with self.publish:
            self.stop.set()
        self.cancel()
        self.running.clear()
        while True:
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                break
        for _ in self.threads:
            try:
                self.jobs.put_nowait(None)
            except queue.Full:
                break
        self.threads.clear()
        while not self.answers.empty():
            self.answers.get_nowait()


class History:
    """Session-only copy-on-write batches. Publish rows and index in one assignment."""

    def __init__(self):
        self.version = 0
        self.snapshot: tuple[tuple, dict[str, list[str]]] = ((), {})

    def commit(self, rows):
        recent = deque(self.snapshot[0], maxlen=300)
        for host, text in rows:
            recent.append((host, fleet.diagnostic(text)[:2048]))
        index: dict[str, list[str]] = {}
        for host, text in recent:
            index.setdefault(host, []).append(text)
        self.snapshot = (tuple(recent), index)
        self.version += 1

    def text(self, host=None):
        events, index = self.snapshot
        return "\n".join(index.get(host, []) if host else (msg for _, msg in events))
