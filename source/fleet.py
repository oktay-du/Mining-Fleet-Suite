"""Local controller. No server, passwords or shell command API."""

import argparse
import contextlib
import hashlib
import json
import math
import os
import queue
import re
import socket
import statistics
import subprocess as sp
import sys
import threading
import time
import uuid
from pathlib import Path

import nodes
import releases
import syncmesh
from platform_win import boot_identity

ROOT = Path(__file__).resolve().parent
HOME = Path.home() / ".mining-suite"
WIN = os.name == "nt"
EXAMPLE = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
RUN = (
    [sys.executable]
    if getattr(sys, "frozen", False)
    else [sys.executable, str(ROOT / "fleet.py")]
)


def worker_environment():
    env = releases.clean_environment()
    if WIN:
        # Only the local Python worker inherits this preference.
        env["PYTHON_JIT"] = "0" if os.getenv("MINING_FLEET_JIT") == "0" else "1"
        if env["PYTHON_JIT"] == "0":
            env["MINING_FLEET_JIT"] = "0"
    return env


def read(name, default=None):
    releases.reject_links(HOME / name)
    try:
        return json.loads((HOME / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save(name, data):
    releases.reject_links(HOME / name)
    HOME.mkdir(mode=0o700, exist_ok=True, parents=True)
    temp = HOME / (name + "." + uuid.uuid4().hex)
    try:
        with temp.open("x", encoding="utf-8") as out:
            json.dump(data, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        temp.replace(HOME / name)
    finally:
        temp.unlink(missing_ok=True)


@contextlib.contextmanager
def lock(name):
    HOME.mkdir(mode=0o700, exist_ok=True, parents=True)
    releases.reject_links(HOME / (name + ".lock"))
    with (HOME / (name + ".lock")).open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Already running or busy") from exc
        yield


def worker():
    return re.sub("[^a-z0-9_-]", "-", socket.gethostname().lower())[:20].strip("-_") or "rig"


def login(c, role):
    return (
        c[role + "_login"].replace("{account}", c["account"]).replace("{worker}", c["worker"])
    )


def validate(data):
    c = dict(data)
    for k in ("quantus_kernel", "cpu_mode", "opca_address", "opca_pool"):
        c.setdefault(k, EXAMPLE[k])
    if set(c) != set(EXAMPLE) or any(type(c[k]) is not type(v) for k, v in EXAMPLE.items()):
        raise ValueError("Unexpected fields or types")
    if c["worker"] == "auto":
        c["worker"] = worker()
    for key, pattern in {
        "worker": r"[a-zA-Z0-9_][\w-]{0,30}",
        "account": r"[\w.:-]{1,160}",
        "algorithm": r"[a-z0-9][a-z0-9_-]{0,39}",
    }.items():
        if not re.fullmatch(pattern, c[key], re.ASCII):
            raise ValueError("Invalid " + key)
    if not 1 <= c["threads"] <= (os.cpu_count() or 1) or not 55 <= c["max_temp"] <= 85:
        raise ValueError("Invalid thread count or temperature (55–85)")
    if c["quantus_kernel"] not in (0, 1, 2):
        raise ValueError(
            "Use 0 for automatic kernel selection, 1 for standard or 2 for low power"
        )
    if c["quantus_kernel"] and (c["gpu"] != "srb" or c["algorithm"] != "quantus"):
        raise ValueError("Explicit kernel selection is for SRBMiner Quantus only")
    if c["gpu"] not in ("off", "srb", "onezero", "lol") or (not c["cpu"] and c["gpu"] == "off"):
        raise ValueError("Select at least one miner")
    if c["cpu_mode"] not in ("xmr", "opca-pool", "opca-solo"):
        raise ValueError("Unknown CPU mode")
    if c["opca_address"] or c["cpu_mode"] != "xmr":
        prefix = "Pa" if c["cpu_mode"] == "opca-solo" else "P[as]"
        if not re.fullmatch(prefix + r"[1-9A-HJ-NP-Za-km-z]{96}", c["opca_address"]):
            raise ValueError(
                "OPCA needs a public mainnet address (98 characters, solo requires Pa)."
            )
    if c["opca_pool"].lower() in (
        "opca.ariabrain.com:3368",
        "opca.ariabrain.com.:3368",
    ):
        raise ValueError("AriaPool PPLNS uses port 3367. Solo uses the local node.")
    for role in ("cpu", "gpu", "opca"):
        pool = c[role + "_pool"]
        if (
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}:\d{1,5}", pool)
            or not 1 <= int(pool.split(":")[1]) <= 65535
        ):
            raise ValueError("Expected pool host:port")
        if role == "opca":
            continue
        if (
            c["account"] == EXAMPLE["account"]
            and "{account}" in c[role + "_login"]
            and pool.lower() != EXAMPLE[role + "_pool"]
        ):
            raise ValueError(
                "Replace the example account or enter a custom login before changing pools."
            )
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._:/@+-]{0,240}", login(c, role)):
            raise ValueError("Invalid login")
    return c


def config():
    c = read("config.json")
    if c is None:
        raise ValueError("Configure and confirm the payout account first")
    current = read("group-cache.json")
    if read("cluster.json") and current:
        c.update(current["settings"])
    return validate(c)


def group_status():
    cfg = read("cluster.json")
    if not cfg:
        return {}
    cached = read("group-cache.json", {})
    return {
        "member": cfg["member"],
        "master": cached.get("master"),
        "revision": cached.get("revision", 0),
        "role": "Master" if cached.get("master") == cfg["member"] else "Client",
    }


def synchronize(cmd="sync", local=None):
    cfg = read("cluster.json")
    if not cfg:
        raise ValueError("No configuration group set up")
    with lock("sync"):
        cached = read("group-cache.json")
        local = local if local is not None else config()
        value = syncmesh.Group(HOME, cfg).change(cmd, cached, local)
        settings = value["settings"]
        if not isinstance(settings, dict) or set(settings) != set(syncmesh.FIELDS):
            raise ValueError("Invalid shared settings")
        validate(dict(local, **settings))
        if not cached or cached["revision"] < value["revision"]:
            save("group-cache.json", value)
        elif cached != value:
            raise RuntimeError("Unexpected revision. Sync paused.")
        return group_status()


def names(c):
    cpu = "xmrig" if c.get("cpu_mode", "xmr") == "xmr" else "opca"
    return ([cpu] if c["cpu"] else []) + ([c["gpu"]] if c["gpu"] != "off" else [])


def selected(c, profile):
    if profile == "gp102":
        if WIN or c["gpu"] != "srb" or c["algorithm"] != "quantus":
            raise ValueError("Pascal requires Linux and SRBMiner with Quantus")
        return validate(dict(c, cpu=False, quantus_kernel=0, max_temp=min(c["max_temp"], 75)))
    if profile in ("opca-pool", "opca-solo"):
        return validate(dict(c, cpu=True, cpu_mode=profile))
    return c


def cpu_target(c):
    if not c["cpu"]:
        return "CPU off"
    if c["cpu_mode"] == "xmr":
        return "XMR · " + c["cpu_pool"] + " · " + login(c, "cpu")
    target = (
        "Solo · 127.0.0.1:29961" if c["cpu_mode"] == "opca-solo" else "Pool · " + c["opca_pool"]
    )
    return "OPCA " + target + " · " + c["opca_address"]


# The protocol requires a nonempty placeholder, never a user credential.
POOL_PLACEHOLDER = "x"


def plan(c, light=False):
    c = validate(c)
    args = {}
    xmr = None
    if c["cpu"]:
        count = min(c["threads"], 2) if light else c["threads"]
        xmr = {
            "autosave": False,
            "colors": False,
            "print-time": 10,
            "randomx": {"rdmsr": False, "wrmsr": False, "1gb-pages": False},
            "cpu": {
                "enabled": True,
                "priority": 1,
                "huge-pages": c["huge_pages"],
                "rx": [-1] * count,
            },
            "opencl": False,
            "cuda": False,
            "pools": [
                {
                    "algo": "rx/0",
                    "url": c["cpu_pool"],
                    "user": login(c, "cpu"),
                    "pass": POOL_PLACEHOLDER,
                    "keepalive": True,
                }
            ],
        }
        name = names(c)[0]
        if name == "opca":
            solo = c["cpu_mode"] == "opca-solo"
            xmr["pools"] = [
                {
                    "algo": "rx/opca",
                    "coin": "opacra",
                    "url": "127.0.0.1:29961" if solo else c["opca_pool"],
                    "user": c["opca_address"],
                    "pass": POOL_PLACEHOLDER,
                    "daemon": solo,
                    "keepalive": not solo,
                }
            ]
            if not solo:
                xmr["pools"][0]["rig-id"] = c["worker"]
            xmr["cpu"]["rx/opca"] = [-1] * count
        args[name] = ["--config=" + str(HOME / (name + ".json"))]
    gpu = c["gpu"]
    algo, pool, user = c["algorithm"], c["gpu_pool"], login(c, "gpu")
    if gpu == "srb":
        if pool == "quantus.unmineable.com:4444" and algo == "quantus":
            pool = "stratum+ssl://" + pool
        args[gpu] = [
            "--algorithm",
            algo,
            "--disable-cpu",
            "--disable-msr-tweaks",
            "--hashrate-report-interval",
            "15",
            "--disable-gpu-intel",
            "--pool",
            pool,
            "--wallet",
            user,
            "--gpu-off-temperature",
            str(min(c["max_temp"], 70) if light else c["max_temp"]),
        ]
        if c["quantus_kernel"]:
            args[gpu] += ["--gpu-kernel", str(c["quantus_kernel"])]
        if light:
            args[gpu] += ["--gpu-intensity", "12"]
    elif gpu == "onezero":
        args[gpu] = [
            "--algo",
            algo,
            "--pool",
            "stratum+tcp://" + pool,
            "--wallet",
            user,
            "--api-disable",
        ]
    elif gpu == "lol":
        args[gpu] = ["--algo", algo, "--pool", pool, "--user", user]
    return xmr, args


def require_payout(c):
    for role, enabled in (
        ("cpu", c["cpu"] and c["cpu_mode"] == "xmr"),
        ("gpu", c["gpu"] != "off"),
    ):
        if enabled and "REPLACE_ME" in login(c, role):
            raise ValueError("Enter your payout account before mining.")


def prepare(c, light=False):
    require_payout(c)
    xmr, args = plan(c, light)
    if xmr:
        save(names(c)[0] + ".json", xmr)
    save("launch.json", args)
    return args


def configure(c):
    with lock("control"), lock("runner"):
        c = validate(c)
        if read("cluster.json"):
            cached = read("group-cache.json", {})
            if not cached:
                raise RuntimeError("Sync first")
            if any(c[k] != cached["settings"][k] for k in syncmesh.FIELDS):
                synchronize("publish", c)
        prepare(c)
        save("config.json", c)
        return {"saved": c["worker"], "miners": names(c)}


def verify(args):
    releases.reject_links(HOME / "bin/versions.json")
    versions = read("bin/versions.json", {})
    for name in args:
        path = HOME / "bin" / releases.binary(name)
        releases.reject_links(path)
        if not releases.verified(path.parent, name, versions.get(name, {}).get("sha256")):
            raise RuntimeError(f"{name} missing or changed. Run update.")


def paused(state, boot):
    return state.get("pause") == "manual" or state.get("pause") == boot


def is_fresh(state, live):
    return (
        isinstance(live, dict)
        and isinstance(state, dict)
        and isinstance(live.get("id"), str)
        and bool(live["id"])
        and live["id"] == state.get("id")
        and type(live.get("at")) in (float, int)
        and 0 <= live["at"] <= 2**53
        and 0 <= time.time() - live["at"] < 12
        and isinstance(live.get("active"), list)
    )


def status():
    state = read("control.json", {"pause": "manual"})
    config_snapshot = read("config.json") or {}
    node = read("node.json")
    info = read("live.json", {})
    if not is_fresh(state, info):
        info = {}
    return {
        "host": socket.gethostname(),
        "group": group_status(),
        "worker": config_snapshot.get("worker"),
        "pause": "manual"
        if state.get("pause") == "manual"
        else "boot"
        if paused(state, boot_identity())
        else "off",
        "profile": state.get("profile", "normal"),
        "cpu_mode": state.get("cpu_mode", config_snapshot.get("cpu_mode", "xmr")),
        "node": nodes.status(node or {}) if node or config_snapshot.get("opca_address") else {},
        "active": info.get("active", []),
        "stats": info.get("stats", {}),
        "error": info.get("error", ""),
        "autostart": autopath().exists(),
    }


def stop(manual):
    with lock("control"):
        state = read("control.json", {})
        state["stop_request"] = uuid.uuid4().hex
        state["pause"] = (
            "manual" if manual or state.get("pause") == "manual" else boot_identity()
        )
        save("control.json", state)
    for _ in range(60):
        try:
            with lock("runner"):
                if state.get("profile") == "gp102" and not WIN:
                    for _ in range(150):
                        if (
                            not Path("/run/modprobe.d/mining-gp102.conf").exists()
                            and not Path("/sys/module/nvidia_rs").exists()
                        ):
                            break
                        time.sleep(0.2)
                    else:
                        raise RuntimeError("Driver switch not confirmed. Check GPU status.")
                return status()
        except RuntimeError:
            time.sleep(0.2)
    raise RuntimeError("Stop requested, shutdown not confirmed")


def check_external(allow_gpu=False):
    """Avoid a second load when another launcher owns the miner."""
    if os.name == "nt":
        output = sp.check_output(
            [releases.system_tool("tasklist.exe"), "/fo", "csv", "/nh"],
            timeout=10,
            env=releases.clean_environment(),
            stdin=sp.DEVNULL,
            errors="replace",
            creationflags=sp.CREATE_NO_WINDOW,
        )
        busy = [
            name
            for name in releases.CATALOG.keys() - {"opacrad"}
            if ('"' + releases.binary(name).lower() + '"') in output.lower()
        ]
    else:
        running = set()
        for path in Path("/proc").glob("[0-9]*/comm"):
            try:
                name = path.read_text().strip().lower()
                if (
                    allow_gpu
                    and name == "srbminer-multi"
                    and b"--disable-cpu"
                    in path.with_name("cmdline").read_bytes().split(b"\x00")
                ):
                    continue
                running.add(name)
            except OSError:
                pass
        busy = [
            name
            for name in releases.CATALOG.keys() - {"opacrad"}
            if releases.binary(name).lower() in running
        ]
    if busy:
        raise RuntimeError("External miners active: " + ", ".join(busy))


def start(profile=None):
    with lock("control"):
        state = read("control.json", {"pause": "manual"})
        if not profile and (not autopath().exists() or paused(state, boot_identity())):
            return {"skipped": True}
        with lock("runner"):
            if read("cluster.json"):
                try:
                    synchronize()
                except syncmesh.Unavailable:
                    if not read("group-cache.json"):
                        raise
            requested = profile or ("light" if state.get("profile") == "light" else "normal")
            c = selected(config(), requested)
            require_payout(c)
            if c["cpu"] and c["cpu_mode"] == "opca-solo":
                nodes.require_ready(read("node.json", {}))
            legacy = not WIN and read("legacy.json", {}).get("managed")
            if legacy and (requested not in ("opca-pool", "opca-solo") or c["gpu"] != "off"):
                raise ValueError("Start the normal profile via mining-profile")
            if legacy:
                check_external(allow_gpu=True)
            else:
                check_external()
            verify(names(c))
            run_id = uuid.uuid4().hex
            state = {
                "id": run_id,
                "pause": "",
                "profile": requested,
                "cpu_mode": c["cpu_mode"] if c["cpu"] else "off",
            }
            save("control.json", state)
        try:
            command = RUN + ["run", run_id]
            if requested == "gp102":
                if os.name != "posix":
                    raise ValueError("Linux only")
                import drivers
                import gp102

                rows = drivers.bindings()
                helper = gp102.directory(rows) / gp102.SESSION.name
                releases.reject_links(helper)
                releases.trusted_root(helper)
                if not gp102.ready(drivers.run, rows):
                    raise ValueError("Recheck the installed session before starting")
                command = [
                    releases.system_tool("sudo"),
                    "-n",
                    "/usr/bin/python3",
                    "-I",
                    str(helper),
                    "switch",
                    str(os.getuid()),
                    str(ROOT / "fleet.py"),
                    run_id,
                ]
            if not Path(command[0]).is_absolute() or not Path(command[0]).is_file():
                raise ValueError("Invalid runner path")
            releases.reject_links(HOME / "runner.log")
            if (HOME / "runner.log").exists() and (HOME / "runner.log").stat().st_nlink != 1:
                raise ValueError("Unexpected log hardlink")
            with (HOME / "runner.log").open("w") as out:
                child = sp.Popen(
                    command,
                    env=worker_environment(),
                    stdin=sp.DEVNULL,
                    stdout=out,
                    stderr=sp.STDOUT,
                    creationflags=sp.CREATE_NEW_CONSOLE if os.name == "nt" else 0,
                    start_new_session=not WIN,
                )
            for _ in range(1600 if requested == "gp102" else 60):
                if child.poll() is not None:
                    raise RuntimeError("Startup failed. See runner.log")
                info = read("live.json", {})
                if info.get("id") == run_id and info.get("active"):
                    return status()
                time.sleep(0.1)
            raise RuntimeError("Startup timeout")
        except BaseException:
            save("control.json", dict(state, pause="manual"))
            raise


def rates(line):
    match = re.search(
        r"(?:speed\s+\S+\s+|total:\s*|hashrate[: ]+)([\d.]+)(?:\s+(?:[\d.]+|n/a)){0,2}\s*([kmgt]?)h/s",
        line,
        re.IGNORECASE,
    )
    if match:
        try:
            rate = float(match[1]) * 1000 ** " kmgt".index(match[2].lower() or " ")
        except (ValueError, OverflowError):
            return None
        return rate if math.isfinite(rate) else None
    return None


# Untrusted process output may include credentials, full requests and local paths.
# Drop a sensitive line as a whole, including quoted values containing spaces.
_SENSITIVE = re.compile(
    r"(?i)(?:\b(?:authorization|bearer|password|passphrase|passwd|secret|token|wallet|"
    r"api[-_ ]?key|private[-_ ]?key|account|login|cookie|credentials?|seed phrase)\b"
    r"|(?:^|[-_])(?:pass|password|secret|token|login|wallet|key)\b"
    r"|://[^/\s]+@|[?&][^\s=]+=|\b[A-Z]:[\\/]|/(?:home|Users)/"
    r"|\b[A-Za-z0-9_-]{48,}\b|\bsk-[A-Za-z0-9_-]{12,})"
)


def diagnostic(value):
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(value))
    if _SENSITIVE.search(text):
        return "[redacted]"
    return text


def runner_message(line):
    """Keep useful telemetry without copying arbitrary vendor stdout into runner.log."""
    rate = rates(line)
    counts = re.search(r"\bA:(\d{1,20})\s+R:(\d{1,20})\b", line)
    parts = []
    if rate is not None:
        parts.append(f"{rate:g} H/s")
    if counts:
        parts.append(f"A:{counts[1]} R:{counts[2]}")
    elif event := re.search(r"\b(accepted|rejected)\b", line, re.I):
        parts.append(event[1].lower())
    return " ".join(parts) or "status"


def observe(name, process, messages):
    with process.stdout:
        for line in process.stdout:
            with contextlib.suppress(queue.Full):
                messages.put_nowait((name, line.strip()[:1024]))


def shutdown(children):
    for child in children.values():
        if child.poll() is None:
            child.terminate()
    for child in children.values():
        try:
            child.wait(3)
        except sp.TimeoutExpired:
            child.kill()
            child.wait(3)


def run(run_id):
    with lock("runner"):
        state = read("control.json", {})
        if state.get("id") != run_id or state.get("pause"):
            return
        if WIN:
            from platform_win import own_miner_processes

            own_miner_processes()
        if state["profile"] == "gp102" and not Path("/sys/module/nvidia_rs").exists():
            raise RuntimeError("GP102 driver session missing")
        c = selected(config(), state["profile"])
        args = prepare(c, state["profile"] == "light")
        if state["profile"] == "gp102":
            args["srb"].append("--disable-worker-watchdog")
        verify(args)
        children, stats, messages = {}, {}, queue.Queue(1000)
        error = ""
        try:
            for name, flags in args.items():
                exe = HOME / "bin" / releases.binary(name)
                verify([name])
                proc = sp.Popen(
                    [str(exe), *flags],
                    env=releases.clean_environment(),
                    cwd=exe.parent,
                    stdin=sp.DEVNULL,
                    stdout=sp.PIPE,
                    stderr=sp.STDOUT,
                    text=True,
                    errors="replace",
                    creationflags=sp.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0,
                )
                children[name] = proc
                stats[name] = {"accepted": 0, "rejected": 0}
                threading.Thread(
                    target=observe, args=(name, proc, messages), daemon=True
                ).start()
            while read("control.json") == state:
                for _ in range(400):
                    try:
                        name, line = messages.get_nowait()
                    except queue.Empty:
                        break
                    if sys.stdout.seekable() and sys.stdout.tell() > 4 * 1024 * 1024:
                        sys.stdout.seek(0)
                        sys.stdout.truncate()
                    line = re.sub(r"\x1b\[[;\d]*m", "", line)
                    print(name, runner_message(line), flush=True)
                    item = stats[name]
                    if (rate := rates(line)) is not None:
                        item.update(hs=rate, measured=time.time())
                    if (
                        (match := re.search(r"\bA:(\d+)\s+R:(\d+)", line))
                        or "Hashrate" in line
                        and (match := re.search(r"\s(\d+)\s+(\d+)\s+\d+\s*$", line))
                    ):
                        item.update(accepted=int(match[1]), rejected=int(match[2]))
                    elif match := re.search(r"\b(accepted|rejected)\b", line, re.IGNORECASE):
                        item[match[1].lower()] += 1
                live = [n for n, p in children.items() if p.poll() is None]
                error = ", ".join(
                    n + " exited " + str(p.returncode)
                    for n, p in children.items()
                    if n not in live
                )
                if not live:
                    break
                save(
                    "live.json",
                    {
                        "id": run_id,
                        "active": live,
                        "stats": stats,
                        "at": time.time(),
                        "error": error,
                    },
                )
                time.sleep(1)
        finally:
            shutdown(children)
            save(
                "live.json",
                {"id": run_id, "active": [], "at": time.time(), "error": error},
            )


def benchmark(counts, seconds=35):
    """Use a separate stress config. Publishing a result is an explicit action."""
    with lock("runner"):
        c = config()
        check_external()
        if not c["cpu"] or not 25 <= seconds <= 300 or not 1 <= len(counts) <= 10:
            raise ValueError("Enable CPU and supply 1–10 counts and 25–300 seconds")
        verify([names(c)[0]])
        results = []
        initial = read("control.json")
        save("bench.json", {"pending": True})
        exe = HOME / "bin" / releases.binary(names(c)[0])
        algorithm = "rx/0" if c["cpu_mode"] == "xmr" else "rx/opca"
        for count in counts:
            candidate = dict(c, threads=count)
            xmr, _ = plan(candidate)
            if xmr is None:
                raise ValueError("CPU profile required")
            xmr["pools"] = []
            save("stress.json", xmr)
            cmd = [
                str(exe),
                "--config=" + str(HOME / "stress.json"),
                "--stress",
                "--algo=" + algorithm,
                "--print-time=5",
            ]
            q, samples, pages = queue.Queue(), [], []
            verify([names(c)[0]])
            child = sp.Popen(
                cmd,
                env=releases.clean_environment(),
                cwd=exe.parent,
                stdin=sp.DEVNULL,
                stdout=sp.PIPE,
                stderr=sp.STDOUT,
                text=True,
                errors="replace",
                creationflags=sp.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0,
            )
            threading.Thread(target=observe, args=("xmrig", child, q), daemon=True).start()
            try:
                deadline = time.monotonic() + seconds
                while time.monotonic() < deadline:
                    if read("control.json") != initial:
                        raise RuntimeError("Benchmark cancelled")
                    if child.poll() is not None:
                        raise RuntimeError("Stress test terminated")
                    try:
                        _, line = q.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    if (v := rates(line)) and v > 0:
                        samples.append(v)
                    if "huge pages" in line.lower():
                        pages.append(line.strip())
            finally:
                shutdown({"xmrig": child})
            if len(samples) < 2:
                raise RuntimeError("Too few samples. Increase --seconds.")
            results.append(
                {
                    "threads": count,
                    "median_hs": statistics.median(samples),
                    "samples": samples,
                    "pages": pages,
                }
            )
        report = {
            "config": fingerprint(c),
            "results": results,
            "best": max(results, key=lambda r: r["median_hs"])["threads"],
        }
        save("bench.json", report)
        return report


def check_shared_gpu():
    # The connected AI service only advertises status, never a reservation.
    # Avoid an exclusive benchmark when the shared provider cannot grant a lease.
    preferences = read("desktop-ui.json", {})
    if not isinstance(preferences, dict) or preferences.get("ai", False) is not False:
        raise RuntimeError("Shared GPU reservation unavailable. Benchmark deferred.")


def gpu_benchmark(seconds=180):
    """Measure the active GPU profile on its configured pool, with explicit consent."""
    if not 90 <= seconds <= 600:
        raise ValueError("Choose 90–600 seconds")
    with lock("runner"):
        check_shared_gpu()
        check_external()
        c = config()
        key = c["gpu"]
        if key == "off":
            raise ValueError("GPU disabled")
        verify([key])
        args = prepare(c)[key]
        initial = read("control.json")
        exe = HOME / "bin" / releases.binary(key)
        child = sp.Popen(
            [str(exe), *args],
            env=releases.clean_environment(),
            cwd=exe.parent,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
            text=True,
            errors="replace",
        )
        q, samples, watts = queue.Queue(1000), [], []
        accepted = rejected = 0
        threading.Thread(target=observe, args=(key, child, q), daemon=True).start()
        try:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                check_shared_gpu()
                if read("control.json") != initial:
                    raise RuntimeError("Benchmark cancelled")
                if child.poll() is not None:
                    raise RuntimeError("GPU miner exited. Check algorithm and device support.")
                try:
                    _, line = q.get(timeout=0.3)
                except queue.Empty:
                    continue
                line = re.sub(r"\x1b\[[;\d]*m", "", line)
                if v := rates(line):
                    samples.append(v)
                    if m := re.search(r"(?:P:|\s)(\d+(?:\.\d+)?)\s*W", line):
                        power = float(m[1])
                        if math.isfinite(power):
                            watts.append(power)
                if m := re.search(r"\bA:(\d+)\s+R:(\d+)", line):
                    accepted, rejected = int(m[1]), int(m[2])
                elif "share accepted" in line.lower():
                    accepted += 1
                elif "share rejected" in line.lower():
                    rejected += 1
        finally:
            shutdown({key: child})
        if not samples:
            raise RuntimeError("No GPU rate reported. No settings changed.")
        result = {
            "gpu": key,
            "algorithm": c["algorithm"],
            "median_hs": statistics.median(samples),
            "watts": statistics.median(watts) if watts else None,
            "samples": len(samples),
            "accepted": accepted,
            "rejected": rejected,
            "seconds": seconds,
        }
        save("gpu-bench.json", result)
        return result


def fingerprint(c):
    return hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()


def apply_best():
    with lock("control"), lock("runner"):
        c, report = config(), read("bench.json", {})
        if report.get("config") != fingerprint(c):
            raise ValueError("Benchmark missing or stale")
        c = validate(dict(c, threads=report["best"]))
        prepare(c)
        save("config.json", c)
        return {"threads": c["threads"], "applies": "next start"}


def autopath():
    if WIN:
        return (
            Path(os.environ["APPDATA"])
            / "Microsoft/Windows/Start Menu/Programs/Startup/Mining Fleet Suite.cmd"
        )
    return Path.home() / ".config/systemd/user/mining-fleet-suite.service"


def autostart(enable):
    target = autopath()
    releases.reject_links(target)
    if enable:
        config()
        if any(any(ord(c) < 32 or c in '$!\\"' for c in part) for part in RUN) and not WIN:
            raise ValueError("Unsafe service path")
        target.parent.mkdir(parents=True, exist_ok=True)
        if WIN:
            if any(x in "".join(RUN) for x in '%"\r\n'):
                raise ValueError("Unsafe launcher path")
            target.write_text(
                "@echo off\n" + " ".join('"' + x + '"' for x in RUN) + " boot\n",
                encoding="mbcs",
            )
        else:
            import shlex

            target.write_text(
                "[Unit]\nDescription=Mining Fleet Suite\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart="
                + shlex.join(RUN + ["boot"]).replace("%", "%%")
                + "\n[Install]\nWantedBy=default.target\n"
            )
            sp.run(
                [releases.system_tool("systemctl"), "--user", "daemon-reload"],
                check=True,
                timeout=30,
                env=releases.clean_environment(),
                stdin=sp.DEVNULL,
            )
            sp.run(
                [releases.system_tool("systemctl"), "--user", "enable", target.name],
                check=True,
                timeout=30,
                env=releases.clean_environment(),
                stdin=sp.DEVNULL,
            )
    else:
        if not WIN and target.exists():
            sp.run(
                [releases.system_tool("systemctl"), "--user", "disable", target.name],
                check=True,
                timeout=30,
                env=releases.clean_environment(),
                stdin=sp.DEVNULL,
            )
        target.unlink(missing_ok=True)
    return {"autostart": target.exists(), "pause_preserved": True}


ACTIONS = (
    "settings-read",
    "settings-apply",
    "driver-status",
    "driver-install",
    "driver-quantus",
    "driver-stock",
    "status",
    "start",
    "light",
    "stop",
    "disable",
    "check",
    "update",
    "auto-on",
    "auto-off",
    "apply",
    "configure",
    "opca-pool",
    "opca-solo",
    "sync",
    "node-start",
    "node-stop",
    "node-status",
    "node-install",
)


def switch_legacy_cpu(mode):
    """Explicit OPCA only. Never change GPU services or boot preferences."""
    if (
        WIN
        or mode not in ("opca-pool", "opca-solo")
        or not read("legacy.json", {}).get("managed")
    ):
        raise ValueError("No matching Linux profile")
    with lock("switch"):
        synchronize()
        c = selected(config(), mode)
        if c["gpu"] != "off":
            raise ValueError("Legacy services control the GPU")
        if mode == "opca-solo":
            nodes.require_ready(read("node.json", {}))
        verify(["opca"])
        with lock("runner"):
            active = (
                sp.run(
                    [releases.system_tool("systemctl"), "is-active", "--quiet", "mining-cpu"],
                    env=releases.clean_environment(),
                    stdin=sp.DEVNULL,
                    check=False,
                    timeout=6,
                ).returncode
                == 0
            )
            if active:
                sp.run(
                    [
                        releases.system_tool("sudo"),
                        "-n",
                        releases.system_tool("systemctl"),
                        "stop",
                        "mining-cpu",
                    ],
                    check=True,
                    timeout=45,
                    env=releases.clean_environment(),
                    stdin=sp.DEVNULL,
                )
        stop_id = read("control.json", {}).get("stop_request")
        try:
            return start(mode)
        except Exception:
            if active and read("control.json", {}).get("stop_request") == stop_id:
                sp.run(
                    [
                        releases.system_tool("sudo"),
                        "-n",
                        releases.system_tool("systemctl"),
                        "start",
                        "mining-cpu",
                    ],
                    check=True,
                    timeout=45,
                    env=releases.clean_environment(),
                    stdin=sp.DEVNULL,
                )
            raise


def action(cmd, data=None):
    if cmd in ("settings-read", "settings-apply"):
        import optimizer

        if cmd == "settings-read":
            return optimizer.inventory()
        with lock("settings"):
            return optimizer.execute(data)
    if cmd == "driver-quantus":
        import drivers
        import gp102

        if WIN or read("legacy.json", {}).get("managed"):
            raise ValueError(
                "Only available on Linux app targets without legacy mining services"
            )
        with lock("driver"):
            if not gp102.ready(drivers.run):
                raise ValueError("Install the Pascal profile for the running kernel first")
            gp102.check_userspace(drivers.bindings(), drivers.run)
            return start("gp102")
    if cmd.startswith("driver-"):
        import drivers

        if cmd == "driver-status":
            return drivers.status()
        with lock("driver"):
            return drivers.action(cmd)
    if cmd in ("sync", "takeover"):
        return synchronize(cmd)
    if cmd == "node-install":
        with lock("node-install"):
            folder = HOME / "node"
            cfg = read("node.json", {})
            if (
                cfg.get("exe")
                and Path(cfg["exe"]).exists()
                and Path(cfg["exe"]).parent != folder
            ):
                raise ValueError("External node registered. Update through its publisher.")
            if nodes.programs() or nodes.status(cfg)["online"]:
                raise ValueError("Opacra already running. No changes.")
            update = releases.refresh(folder, ["opacrad"], True)
            with lock("control"):
                nodes.register(folder / nodes.EXE, read, save)
            return update
    if cmd in ("node-start", "node-stop", "node-status", "node-add"):
        with lock("control"):
            if cmd == "node-add":
                return nodes.register(data, read, save)
            if cmd == "node-stop":
                state = read("control.json", {})
                if state.get("cpu_mode") == "opca-solo" and not state.get("pause"):
                    with lock("runner"):
                        return nodes.control(cmd, read, save)
            return nodes.control(cmd, read, save)
    if cmd in ("opca-pool", "opca-solo"):
        if read("legacy.json", {}).get("managed"):
            return switch_legacy_cpu(cmd)
        return start(cmd)
    if cmd == "status":
        return status()
    if cmd == "configure":
        return configure(data)
    if cmd in ("check", "update"):
        with (
            lock("control"),
            lock("runner") if cmd == "update" else contextlib.nullcontext(),
        ):
            c = config()
            miners = ["opca"] if read("legacy.json", {}).get("managed") else names(c)
            if c["opca_address"] and "opca" not in miners:
                miners.append("opca")
            return releases.refresh(HOME / "bin", miners, cmd == "update")
    if cmd in ("start", "light", "boot"):
        return start({"start": "normal", "light": "light"}.get(cmd))
    if cmd in ("stop", "disable"):
        return stop(cmd == "disable")
    if cmd in ("auto-on", "auto-off"):
        return autostart(cmd == "auto-on")
    if cmd == "apply":
        return apply_best()
    raise ValueError("Unknown action")


def main():
    if sys.argv[1:] in (["--mcp"], ["--version"]):
        import suite_link

        if sys.argv[1] == "--mcp":
            return suite_link.main(["mcp"])
        print("Mining Fleet Suite", suite_link.VERSION)
        return
    if sys.argv[1:2] == ["--cli"]:
        import suite_link

        return suite_link.main(sys.argv[2:] or ["commands"])
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        choices=ACTIONS
        + (
            "takeover",
            "boot",
            "run",
            "bench",
            "gpu-bench",
            "gui",
            "init",
            "preview",
            "node-add",
        ),
    )
    p.add_argument("value", nargs="?")
    p.add_argument("--seconds", type=int, default=35)
    a = p.parse_args()
    if a.action in ("bench", "gpu-bench") and WIN:
        from platform_win import own_miner_processes

        own_miner_processes()
    if a.action == "node-add" and not a.value:
        p.error("Missing local opacrad path")
    if a.action == "gui":
        import dashboard

        return dashboard.show()
    if a.action == "run":
        if not a.value:
            p.error("Missing run id")
        return run(a.value)
    if a.action == "init":
        if read("config.json") is not None:
            p.error("Already configured. Use the dashboard.")
        c = dict(EXAMPLE)
        print("Payout placeholder:", c["account"])
        print("Replace it to receive rewards yourself.")
        c["account"] = input("Public account: ").strip()
        c = validate(c)
        print(json.dumps(c, indent=2))
        if input("Confirm payout to " + c["account"] + " by typing YES: ") != "YES":
            return
        result = configure(c)
    elif a.action == "bench":
        result = benchmark(
            [int(x) for x in (a.value or str(config()["threads"])).split(",")],
            a.seconds,
        )
    elif a.action == "gpu-bench":
        c = config()
        print(c["gpu"], c["gpu_pool"], login(c, "gpu"))
        if input("Mine on this pool for 180 seconds? Type YES: ") != "YES":
            return
        result = gpu_benchmark()
    elif a.action == "preview":
        result = plan(config())
    else:
        result = action(
            a.action,
            json.load(sys.stdin)
            if a.action in ("configure", "settings-apply")
            else a.value
            if a.action == "node-add"
            else None,
        )
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, KeyError, sp.SubprocessError) as exc:
        sys.exit(diagnostic(exc))
