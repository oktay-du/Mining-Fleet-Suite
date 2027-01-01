"""Local Opacra node adapter. No private keys, network RPC listeners or remote executable selection."""

import http.client
import json
import os
import re
import subprocess as sp
import time
from pathlib import Path

import releases

HOST, PORT = "127.0.0.1", 29961
WIN = os.name == "nt"
EXE = "opacrad.exe" if WIN else "opacrad"


def rpc(method, timeout=1.2):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        conn.request("POST", "/" + method, b"{}", {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError("Opacra RPC HTTP " + str(response.status))
        data = json.loads(response.read(65536))
        if not isinstance(data, dict) or data.get("status") != "OK":
            raise RuntimeError("Opacra RPC not ready")
        return data
    finally:
        conn.close()


def programs():
    """Find opacrad only, including processes still waiting for checkpoints."""
    if os.name == "nt":
        rows = sp.check_output(
            [
                releases.system_tool("tasklist.exe"),
                "/fi",
                "imagename eq opacrad.exe",
                "/fo",
                "csv",
                "/nh",
            ],
            timeout=4,
            errors="replace",
            env=releases.clean_environment(),
            stdin=sp.DEVNULL,
            creationflags=sp.CREATE_NO_WINDOW,
        )
        return {int(x) for x in re.findall(r'(?im)^"opacrad\.exe","(\d+)"', rows)}
    result = set()
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            if path.read_text().strip() == EXE:
                result.add(int(path.parent.name))
        except OSError:
            continue
    return result


def owns_port(pid):
    if not pid:
        return False
    try:
        if os.name == "nt":
            rows = sp.check_output(
                [releases.system_tool("netstat.exe"), "-ano", "-p", "tcp"],
                timeout=4,
                errors="replace",
                env=releases.clean_environment(),
                stdin=sp.DEVNULL,
                creationflags=sp.CREATE_NO_WINDOW,
            )
            return any(
                len(parts) == 5
                and parts[1:3] == [f"{HOST}:{PORT}", "0.0.0.0:0"]
                and parts[-1] == str(pid)
                for parts in map(str.split, rows.splitlines())
            )
        rows = sp.check_output(
            [releases.system_tool("ss"), "-H", "-ltnp", "sport", "=", f":{PORT}"],
            errors="replace",
            env=releases.clean_environment(),
            stdin=sp.DEVNULL,
            timeout=4,
        )
        return any(
            f"{HOST}:{PORT} " in line and f"pid={pid}," in line for line in rows.splitlines()
        )
    except (OSError, sp.SubprocessError):
        return False


def register(path, read, save):
    exe = Path(path).expanduser().absolute()
    releases.reject_links(exe)
    exe = exe.resolve(strict=True)
    if exe.name.lower() != EXE or not exe.is_file() or not os.access(exe, os.X_OK):
        raise ValueError("Select " + EXE + " locally")
    prior = read("node.json", {})
    registration = {"exe": str(exe), "sha256": releases.checked_file(exe)}
    save("node-local.json", registration)
    save("node.json", {**prior, **registration})
    return {"registered": EXE, "rpc": f"{HOST}:{PORT}"}


def status(cfg, inspect=False):
    result = {
        "registered": bool(cfg.get("exe")),
        "ready": False,
        "managed": False,
        "online": False,
        "state": "offline",
    }
    try:
        data = rpc("get_info")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException):
        if inspect and programs():
            result["state"] = "Process running · RPC not ready"
        return result
    if data.get("nettype") != "mainnet" or data.get("untrusted") or data.get("restricted"):
        return dict(result, state="Local mainnet node required")
    h, t = int(data.get("height", 0)), int(data.get("target_height", 0))
    peers = int(data.get("outgoing_connections_count", 0)) + int(
        data.get("incoming_connections_count", 0)
    )
    ready = bool(
        h and h >= t and data.get("synchronized") and not data.get("busy_syncing") and peers
    )
    label = "ready" if ready else "no peers" if not peers else "syncing …"
    managed = bool(
        cfg.get("pid")
        and data.get("start_time", 0) >= cfg.get("since", 0)
        and owns_port(cfg["pid"])
    )
    return dict(
        result,
        online=True,
        height=h,
        target=max(h, t),
        peers=peers,
        ready=ready,
        managed=managed,
        state=label,
        version=data.get("version", ""),
    )


def require_ready(cfg):
    info = status(cfg)
    if not info["ready"]:
        raise RuntimeError(
            f"OPCA Solo · {info['state']} ({info.get('height', 0)}/{info.get('target', 0)}). Start the local node and wait for sync. No pool switch."
        )
    mining = rpc("mining_status")
    if mining.get("active"):
        raise RuntimeError("The node is mining already. Stop wallet mining first.")


def control(action, read, save):
    cfg = read("node.json", {})
    info = status(cfg, inspect=True)
    if action == "node-status":
        return info
    if action == "node-start":
        if info["online"] or info["state"] != "offline" or programs():
            return info
        if not cfg.get("exe"):
            raise ValueError("Register opacrad locally or open Opacra Wallet first.")
        exe = Path(cfg["exe"])
        releases.reject_links(exe)
        if (
            exe.name.lower() != EXE
            or not exe.is_absolute()
            or read("node-local.json", {}) != {"exe": str(exe), "sha256": cfg.get("sha256")}
            or releases.checked_file(exe) != cfg.get("sha256")
        ):
            raise ValueError(
                "Node executable changed. Check and confirm the new version locally."
            )
        since = int(time.time()) - 2
        flags = [
            "--non-interactive",
            "--enforce-dns-checkpointing",
            "--rpc-bind-ip",
            HOST,
            "--rpc-bind-port",
            str(PORT),
            "--no-igd",
            "--check-updates",
            "disabled",
            "--max-concurrency",
            "8",
        ]
        proc = sp.Popen(
            [str(exe), *flags],
            env=releases.clean_environment(),
            cwd=exe.parent,
            stdin=sp.DEVNULL,
            stdout=sp.DEVNULL,
            stderr=sp.DEVNULL,
            creationflags=sp.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=not WIN,
        )
        save("node.json", dict(cfg, pid=proc.pid, since=since))
        time.sleep(0.4)
        if proc.poll() is not None:
            raise RuntimeError("opacrad exited. Check Opacra logs.")
        return dict(
            info,
            state="Start requested · DNS checkpoints may take several minutes",
        )
    if action != "node-stop":
        raise ValueError("Unknown node action")
    if not info["managed"] or cfg["pid"] not in programs():
        raise RuntimeError(
            "No reachable suite-managed node. Manage the wallet node in your wallet."
        )
    if rpc("mining_status").get("active"):
        raise RuntimeError("Stop mining in the node first.")
    if not owns_port(cfg["pid"]):
        raise RuntimeError("Node changed")
    rpc("stop_daemon", timeout=4)
    for _ in range(12):
        time.sleep(0.25)
        if not owns_port(cfg["pid"]):
            save("node.json", {k: cfg[k] for k in ("exe", "sha256")})
            return {"state": "RPC stopped · closing database"}
    return {"state": "Stop requested · check status later"}
