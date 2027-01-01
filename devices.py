"""User-selected OpenSSH targets. No network probes or key distribution."""

import concurrent.futures
import contextvars
import ipaddress
import json
import os
import re
import subprocess as sp
import threading
from contextlib import suppress

import fleet

PACKAGE = (
    "i18n.py",
    "locale-de.json",
    "locale-tr.json",
    "locale-ar.json",
    "suite_ui.py",
    "suite_link.py",
    "INTEGRATION.md",
    "vbios.py",
    "optimizer.py",
    "gpu_panel.py",
    "gpu_models.json",
    "gpu_projects.json",
    "drivers.py",
    "nvguard.py",
    "gp102.py",
    "gp102_session.py",
    "rmapi-3827.patch",
    "fleet.py",
    "nodes.py",
    "syncmesh.py",
    "console.py",
    "dashboard.py",
    "status_board.py",
    "devices.py",
    "releases.py",
    "platform_win.py",
    "config.example.json",
    "README.md",
    "SECURITY.md",
    "THIRD_PARTY.md",
    "LICENSE-DRAFT.md",
    "Windows-Setup.ps1",
)
SSH = [
    "-o",
    "BatchMode=yes",
    "-o",
    "PermitLocalCommand=no",
    "-o",
    "ProxyCommand=none",
    "-o",
    "ForwardX11=no",
    "-o",
    "ControlMaster=no",
    "-o",
    "ControlPath=none",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=6",
    "-o",
    "ForwardAgent=no",
    "-o",
    "ClearAllForwardings=yes",
]
REMOTE = "Mining-Fleet-Suite"


def nearby():
    cmd = ["arp.exe", "-a"] if fleet.WIN else ["ip", "-4", "neigh", "show"]
    out = sp.run(
        [fleet.releases.system_tool(cmd[0]), *cmd[1:]],
        timeout=6,
        env=fleet.releases.clean_environment(),
        stdin=sp.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout
    candidates = set()
    for row in out.splitlines():
        if not re.search(r"(?:[\da-fA-F]{2}[:-]){5}[\da-fA-F]{2}", row):
            continue
        try:
            addr = ipaddress.IPv4Address(row.split()[0])
        except ValueError:
            continue
        if addr.is_private and not (
            addr.is_loopback or addr.is_multicast or addr.is_link_local or addr.is_unspecified
        ):
            candidates.add(addr)
    return [str(a) for a in sorted(candidates)]


def target(host, kind):
    if kind not in ("Windows", "Linux", "Legacy Linux") or not re.fullmatch(
        r"(?:[A-Za-z0-9_][\w.-]{0,39}@)?[A-Za-z0-9][\w.-]{0,200}", host, re.ASCII
    ):
        raise ValueError("Expected SSH alias or user@host")
    return {"host": host, "kind": kind}


class QueryToken(threading.Event):
    """Cancel only read-only SSH processes owned by this query generation."""

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.children = set()

    def set(self):
        super().set()
        with self.lock:
            for child in self.children:
                with suppress(OSError):
                    child.kill()

    def capture(self, args, timeout):
        if self.is_set():
            raise InterruptedError("Query cancelled")
        with sp.Popen(
            args,
            env=fleet.releases.clean_environment(),
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            encoding="utf-8",
            errors="replace",
        ) as child:
            try:
                with self.lock:
                    self.children.add(child)
                    if self.is_set():
                        with suppress(OSError):
                            child.kill()
                stdout, stderr = child.communicate(timeout=timeout)
            except sp.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
            finally:
                with self.lock:
                    self.children.discard(child)
            if self.is_set():
                raise InterruptedError("Query cancelled")
            if child.returncode:
                raise RuntimeError((stderr or stdout or "SSH failed")[-600:].strip())
            return stdout.strip()


query_token: contextvars.ContextVar[QueryToken | None] = contextvars.ContextVar(
    "fleet_query", default=None
)


def invoke(args, data=None, timeout=20):
    if not args or args[0] not in {"ssh", "scp"}:
        raise ValueError("Unexpected SSH operation.")
    prefix = [args[0], *options()]
    tail = args[len(prefix) :]
    if args[: len(prefix)] != prefix or len(tail) < 2:
        raise ValueError("Unexpected SSH options")
    if args[0] == "scp":
        host, sep, folder = tail[-1].partition(":")
        if (
            not sep
            or folder != REMOTE + "/"
            or tail[:-1] != [str(fleet.ROOT / name) for name in PACKAGE]
        ):
            raise ValueError("Unexpected copy destination or files")
        for name in PACKAGE:
            fleet.releases.reject_links(fleet.ROOT / name)
    else:
        if len(tail) != 2 or any(c in tail[1] for c in "\r\n\0"):
            raise ValueError("Unexpected remote command")
        host = tail[0]
    target(host, "Linux")
    args = [fleet.releases.system_tool(args[0]), *args[1:]]
    token = query_token.get()
    if token is not None:
        if prefix[0] != "ssh" or data is not None:
            raise ValueError("Read-only query expected")
        return token.capture(args, timeout)
    r = sp.run(
        args,
        check=False,
        env=fleet.releases.clean_environment(),
        input=json.dumps(data) if data is not None else "",
        timeout=timeout,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout or "SSH failed")[-600:].strip())
    return r.stdout.strip()


def options():
    aliases = fleet.HOME / "ssh.conf"
    fleet.releases.reject_links(aliases)
    if not aliases.exists():
        return SSH + ["-F", "none"]
    info = aliases.stat()
    if (
        not aliases.is_file()
        or info.st_size > 65536
        or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o022))
    ):
        raise PermissionError("Unsafe SSH alias file")
    allowed = {
        "host",
        "hostname",
        "user",
        "port",
        "identityfile",
        "identitiesonly",
        "hostkeyalias",
        "addressfamily",
        "userknownhostsfile",
        "serveraliveinterval",
        "serveralivecountmax",
    }
    for line in aliases.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if (
            len(parts) != 2
            or parts[0].lower() not in allowed
            or any(c in line for c in ("\0", "`", "$", ";", "|"))
        ):
            raise ValueError("Unsupported SSH alias directive")
        if parts[0].lower() == "port" and not (
            parts[1].isascii() and parts[1].isdigit() and 1 <= int(parts[1]) <= 65535
        ):
            raise ValueError("Invalid SSH port")
        if parts[0].lower() in ("user", "hostname", "hostkeyalias") and not re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_.:-]*", parts[1]
        ):
            raise ValueError("Unsupported SSH alias directive")
    return SSH + ["-F", str(aliases)]


def ssh(device, command, data=None, timeout=20):
    host = target(**device)["host"]
    return invoke(["ssh", *options(), host, command], data, timeout)


def register(device):
    name = ssh(device, "hostname")
    if not re.fullmatch(r"[\w.-]{1,254}", name):
        raise ValueError("Unexpected hostname")
    rigs = fleet.read("devices.json", {})
    rigs[device["host"]] = device
    fleet.save("devices.json", rigs)
    return name


def remote(host, action, data=None, *, registered=None):
    if registered is not None and action != "status":
        raise ValueError("Snapshots are read only")
    device = target(
        **(registered if registered is not None else fleet.read("devices.json", {})[host])
    )
    if host != device["host"]:
        raise ValueError("Device registration mismatch")
    if action in ("settings-read", "settings-apply"):
        py = "python" if device["kind"] == "Windows" else "python3"
        return json.loads(
            ssh(
                device,
                f"{py} {REMOTE}/fleet.py {action}",
                data,
                timeout=3000 if action == "settings-apply" else 35,
            )
        )
    if action in ("driver-status", "driver-install", "driver-stock", "driver-quantus"):
        py = "python" if device["kind"] == "Windows" else "python3"
        return json.loads(
            ssh(
                device,
                f"{py} {REMOTE}/fleet.py {action}",
                timeout=2800
                if action == "driver-install"
                else 200
                if action == "driver-quantus"
                else 35,
            )
        )
    if device["kind"] == "Legacy Linux":
        return legacy(device, action)
    windows = device["kind"] == "Windows"
    py = "python" if windows else "python3"
    if action == "install":
        # Fixed destination under the SSH user's home. Only public sources travel.
        check = ssh(
            device,
            py + ' -c "import sys,os;print(os.name,int(sys.version_info>=(3,11)))"',
        )
        if check != ("nt 1" if windows else "posix 1"):
            raise ValueError("Check OS and Python 3.11+ on target")
        ssh(
            device,
            py
            + ' -c "from pathlib import Path;Path('
            + repr(REMOTE)
            + ').mkdir(exist_ok=True)"',
        )
        sources = [str(fleet.ROOT / f) for f in PACKAGE]
        invoke(["scp", *options(), *sources, host + ":" + REMOTE + "/"], timeout=60)
        action = "status"
    if action == "reboot":
        return ssh(device, "shutdown.exe /r /t 0" if windows else "systemctl reboot")
    if action not in fleet.ACTIONS:
        raise ValueError("Invalid device action")
    result = ssh(
        device,
        f"{py} {REMOTE}/fleet.py {action}",
        data,
        300
        if action in ("update", "node-install")
        else 60
        if action in ("stop", "disable")
        else 25,
    )
    return json.loads(result)


def poll():
    devices = fleet.read("devices.json", {})

    def status(host):
        try:
            return remote(host, "status", registered=devices[host])
        except (
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
            sp.SubprocessError,
        ) as e:
            return {"error": str(e)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        return dict(
            zip(
                devices,
                (
                    pool.map(status, devices, buffersize=6)
                    if fleet.sys.version_info >= (3, 14)
                    else pool.map(status, devices)
                ),
                strict=True,
            )
        )


def legacy(device, action):
    """Adapter for existing Linux installations with mining-profile and journald."""
    profile = "sudo -n /usr/local/sbin/mining-profile "
    service = "mining-fleet-boot.service"
    commands = {
        "start": profile + "start normal",
        "stop": profile + "stop normal",
        "auto-on": "sudo -n systemctl enable " + service,
        "auto-off": "sudo -n systemctl disable " + service,
        "disable": "sudo -n systemctl disable " + service + " && " + profile + "stop normal",
        "reboot": "sudo -n systemctl reboot",
    }
    suite = "python3 Mining-Fleet-Suite/fleet.py "
    if action in (
        "node-start",
        "node-stop",
        "node-install",
        "node-status",
        "opca-solo",
        "opca-pool",
        "sync",
        "update",
        "check",
    ):
        return json.loads(
            ssh(
                device,
                "test -f ~/.mining-suite/legacy.json && " + suite + action,
                timeout=320 if action in ("node-install", "update") else 90,
            )
        )
    if action != "status":
        if action not in commands:
            raise ValueError(
                "Existing system services. Use the original installer for this action."
            )
        before = ""
        if action in ("start", "stop", "disable"):
            before = (
                "if test -f ~/.mining-suite/legacy.json; then "
                + suite
                + "disable >/dev/null || exit 1; fi; "
            )
        return ssh(device, before + commands[action], timeout=70) or "OK"
    cmd = (
        "hostname; systemctl is-enabled " + service + "; "
        "test -f /run/mining-fleet-pause && echo paused || echo ready; "
        "for u in mining-cpu mining-gpu mining-gpu-tu116; do "
        "if systemctl is-active --quiet $u; then echo UNIT=$u; "
        "pid=$(systemctl show -p MainPID --value $u); journalctl -b -u $u _PID=$pid --since '6 minutes ago' -n 300 --no-pager -o cat "
        "| grep -iE 'speed 10s|hashrate |total:|#[0-9]+ +.*[kmgt]?H/s' | tail -24; fi; done; true"
    )
    cmd += "; if test -f ~/.mining-suite/legacy.json; then echo SUITE=$(python3 Mining-Fleet-Suite/fleet.py status); fi"
    host, auto, pause, *lines = ssh(device, cmd).splitlines()
    extra = {}
    if lines and lines[-1].startswith("SUITE="):
        extra = json.loads(lines.pop()[6:])
    stats, active = {}, []
    key = ""
    item = None
    for line in lines:
        if line.startswith("UNIT="):
            key = "xmrig" if line.endswith("cpu") else line[5:]
            active.append(key)
            item = stats[key] = {}
        elif item is not None:
            line = re.sub(r"\x1b\[[;\d]*m", "", line)
            card = re.search(
                r"#(\d+)\s+(.+?)\s+([\d.]+)\s+([kmgt]?)H/s\s+", line, re.IGNORECASE
            )
            if card and key != "xmrig":
                rate = float(card[3]) * 1000 ** " kmgt".index(card[4].lower() or " ")
                item.setdefault("cards", {})[card[1]] = (
                    f"{card[2].strip()} {rate / 1e6:.1f} MH/s"
                )
                continue
            if (v := fleet.rates(line)) is not None:
                item["hs"] = v
                item["measured"] = fleet.time.time()
                if key != "xmrig" and (match := re.search(r"\s(\d+)\s+(\d+)\s+\d+\s*$", line)):
                    item.update(accepted=int(match[1]), rejected=int(match[2]))
    active.extend(extra.get("active", []))
    stats.update(extra.get("stats", {}))
    return {
        "node": extra.get("node", {}),
        "cpu_mode": extra.get("cpu_mode", "xmr"),
        "group": extra.get("group", {}),
        "error": extra.get("error", ""),
        "host": host,
        "worker": host,
        "profile": "Legacy · services",
        "active": active,
        "stats": stats,
        "autostart": auto == "enabled",
        "pause": "off"
        if active
        else "manual"
        if auto != "enabled"
        else "boot"
        if pause == "paused"
        else "off",
    }
