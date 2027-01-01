"""Local, read-only inventory and explicit, allow-listed GPU actions."""

import csv
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess as sp
import tarfile
import tempfile
from pathlib import Path
from typing import NotRequired, TypedDict

import drivers
import fleet
import gp102
import releases

MODELS = json.loads((fleet.ROOT / "gpu_models.json").read_text(encoding="utf8"))
PROJECTS = json.loads((fleet.ROOT / "gpu_projects.json").read_text(encoding="utf8"))
INDEX = {p["key"]: p for p in PROJECTS}
SERVICE = "mining-fleet-boot.service"


def card(bus, vendor, code, sub, label, driver, version="", vbios=""):
    key = code + ":" + sub
    model = (
        MODELS["nvidia"].get(key, MODELS["nvidia"].get(code, "")) if vendor == "10de" else ""
    )
    name = label or model or vendor + ":" + code
    mobile = bool(re.search("Laptop|Max-Q|Notebook|Mobile", name + model, re.IGNORECASE))
    match = re.search(r"(?:RTX|GTX) (10|16|20|30|40|50)\d\d", model or name)
    family = "cmp" if "CMP" in name else match[1] if match and model else ""
    return dict(
        bus=bus,
        vendor=vendor,
        code=code,
        sub=sub,
        name=name,
        family=family,
        mobile=mobile,
        driver=driver,
        version=version,
        vbios=vbios,
    )


def cards():
    found = {}
    if shutil.which("nvidia-smi"):
        try:
            raw = drivers.run(
                "nvidia-smi",
                "--query-gpu=pci.bus_id,pci.device_id,pci.sub_device_id,name,driver_version,vbios_version",
                "--format=csv,noheader",
                timeout=6,
            )
            for row in csv.reader(raw.splitlines(), skipinitialspace=True):
                if len(row) != 6:
                    continue
                bus, dev, sub, name, version, rom = row
                bus = bus.lower()[-12:]
                sid = sub.lower().removeprefix("0x").zfill(8)
                found[bus] = card(
                    bus,
                    "10de",
                    dev.lower().removeprefix("0x").zfill(8)[:4],
                    sid[4:] + ":" + sid[:4],
                    name,
                    "nvidia",
                    version,
                    rom,
                )
        except (RuntimeError, OSError, sp.TimeoutExpired):
            pass
    if os.name == "nt":
        # Include adapters that nvidia-smi does not enumerate.
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\VIDEO"
            ) as video:
                seen = set()
                for i in range(winreg.QueryInfoKey(video)[1]):
                    path = winreg.EnumValue(video, i)[1]
                    if not isinstance(path, str):
                        continue
                    path = path.split("\\", 3)[-1]
                    try:
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as dev:
                            hw = winreg.QueryValueEx(dev, "MatchingDeviceId")[0].lower()
                            name = winreg.QueryValueEx(dev, "DriverDesc")[0]
                            ver = winreg.QueryValueEx(dev, "DriverVersion")[0]
                    except OSError:
                        continue
                    m = re.search(r"ven_(\w{4})&dev_(\w{4})", hw)
                    if (
                        not m
                        or hw in seen
                        or any(
                            c["vendor"] == m[1] and c["code"] == m[2] for c in found.values()
                        )
                    ):
                        continue
                    seen.add(hw)
                    bus = "Display " + str(i)
                    sid = re.search(r"subsys_([0-9a-f]{4})([0-9a-f]{4})", hw)
                    sub = sid[2] + ":" + sid[1] if sid else ""
                    found[bus] = card(bus, m[1], m[2], sub, name, "Windows", ver)
        except OSError:
            pass
        return list(found.values())
    result = []
    for item in drivers.bindings():
        bus = item["PCI"]
        path = Path("/sys/bus/pci/devices", bus)

        def number(field, path=path):
            return drivers.read(path / field).removeprefix("0x")

        c = found.get(bus)
        if not c:
            desc = ""
            if shutil.which("lspci"):
                desc = drivers.run("lspci", "-s", bus).partition(": ")[2].split(" (rev")[0]
            c = card(
                bus,
                number("vendor"),
                number("device"),
                number("subsystem_vendor") + ":" + number("subsystem_device"),
                desc,
                item["Driver"],
            )
        c["driver"] = item["Driver"]
        if c["vendor"] == "1002":
            c["vbios"] = drivers.read(path / "vbios_version")
        result.append(c)
    return result


def reason(p, c, info):
    key, family, dev = p["key"], c["family"], c["code"]
    osname = info["os"]
    if osname not in ("Windows", "Linux") or osname[0] not in p["os"]:
        return "For another operating system"
    if c["vendor"] != "10de":
        return "NVIDIA only"
    if info["wsl"]:
        return "WSL does not directly control the GPU"
    if family not in p["families"]:
        return "No matching device profile"
    if key in ("curve", "nvoc", "enc") and c["driver"] not in ("nvidia", "Windows"):
        return "Requires the stock NVIDIA driver"
    if key == "rs" and dev in ("1b06", "1c03"):
        expected = ("580.178.04", "580.196.07") if dev == "1c03" else ("580.178.04",)
        if c["version"] and c["version"] not in expected:
            return "Unverified NVIDIA version · " + c["version"]
    if key in ("ginza", "zihao", "universal", "koh", "ad103") and c["mobile"]:
        return "No laptop profile"
    exact = {
        "ginza": {"2204"},
        "tur": {"1e07"},
        "ad103": {"2704"},
        "koh": {"2684"} if osname == "Windows" else {"1e07"},
        "cmp": {"1f0b"},
    }
    if key in exact and dev not in exact[key]:
        return "PCI ID mismatch"
    if key == "rs" and (
        any(x["code"] in ("1b06", "1c03") for x in info["cards"]) and dev == "2182"
    ):
        return "Prepare Pascal profile on a 1080 Ti or 1060"
    if key == "rs" and info.get("pascal_ready") and dev in ("1b06", "1c03"):
        return "PR #2180 and firmware verified"
    if key == "aar" and family == "20" and not dev.startswith("1e0"):
        return "No TU102 profile"
    if key == "cmp170" and "170HX" not in c["name"]:
        return "Different CMP card"
    if key == "rtx2060" and not (c["mobile"] and "2060" in c["name"]):
        return "RTX 2060 Laptop only"
    if key == "p2p" and sum(x["vendor"] == "10de" for x in info["cards"]) < 2:
        return "Requires multiple NVIDIA cards"
    if key == "rs" and (
        dev not in ("1b06", "1c03", "2182") or info["arch"] not in ("x86_64", "amd64")
    ):
        return "No tested installation profile"
    if (
        key == "rs"
        and dev in ("1b06", "1c03")
        and not info["pascal_ready"]
        and not info["source"]
    ):
        return "Local NVIDIA 580.178.04 firmware source missing"
    return ""


def method(p, info):
    if p["key"] == "rs":
        return "Prepare module"
    if info["arch"] in ("amd64", "x86_64") and p["key"] + "-" + info["os"] in MODELS["assets"]:
        return "Local setup" if p["key"] == "curve" and info["os"] == "Windows" else "Portable"
    return "Manual"


def conflicts(a, b):
    if a == b:
        return False
    ga, gb = set(INDEX[a]["groups"]), set(INDEX[b]["groups"])
    return bool(
        ga & gb
        or ("driver" in ga and "tensor" in gb)
        or ("driver" in gb and "tensor" in ga)
        or ("rs" in (a, b) and (ga | gb) & {"tune", "video", "bios"})
    )


def choose(keys, key):
    return [k for k in keys if k != key and not conflicts(key, k)] + [key]


def filehash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def portable(key, system, local):
    a = MODELS["assets"][key + "-" + system]
    if (
        not re.fullmatch(r"[a-z0-9_-]+", key)
        or not re.fullmatch(r"sha256:[a-f0-9]{64}", a["sha"])
        or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", a["name"])
        or a["name"].endswith(".")
        or type(a["size"]) is not int
        or not 0 < a["size"] <= 512_000_000
    ):
        raise ValueError("Invalid tool metadata")
    root = fleet.HOME / "gpu-tools" / key / a["sha"][7:19]
    if root.resolve() != fleet.HOME.resolve() / "gpu-tools" / key / a["sha"][7:19]:
        raise ValueError("Unexpected tool directory")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < a["size"] * 3 + 8_000_000:
        raise RuntimeError("Insufficient space")
    if not re.fullmatch(
        r"https://github\.com/[\w.-]+/[\w.-]+/releases/download/[\w.-]+/[\w.-]+",
        a["url"],
    ):
        raise ValueError("Unknown package source")
    with tempfile.TemporaryDirectory(dir=root) as temp:
        path = Path(temp) / "package"
        with (
            releases.fetch(a["url"]) as src,
            path.open("xb") as out,
        ):
            if not src.url.startswith("https://"):
                raise ValueError("Unsafe redirect")
            left = a["size"]
            while chunk := src.read(min(left + 1, 262144)):
                left -= len(chunk)
                if left < 0:
                    raise ValueError("Package too large")
                out.write(chunk)
        if left or "sha256:" + filehash(path) != a["sha"]:
            raise ValueError("Package verification failed")
        dest = root / a["name"]
        if key == "curve" and system == "Linux":
            with tarfile.open(path, "r:xz") as tf:
                member = tf.getmember("greencurve/greencurve")
                if not member.isfile() or member.size > 16000000:
                    raise ValueError("Unexpected archive")
                exe = Path(temp) / "greencurve"
                stream = tf.extractfile(member)
                if stream is None:
                    raise ValueError("Unreadable archive member")
                with stream as inp, exe.open("xb") as out:
                    shutil.copyfileobj(inp, out)
                path = exe
                dest = root / "greencurve"
        path.chmod(0o700)
        path.replace(dest)
    if key == "curve" and system == "Windows":
        return "Open setup on the target · " + str(dest)
    return str(dest)


def app_path():
    if fleet.WIN:
        return fleet.autopath().with_name("Mining Fleet Dashboard.cmd")
    return (
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        / "autostart/mining-fleet.desktop"
    )


def app_start(enable):
    f = app_path()
    releases.reject_links(f)
    if not enable:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    run = list(fleet.RUN)
    if any(x in "".join(run) for x in '%"\r\n'):
        raise ValueError("Invalid autostart path")
    if fleet.WIN:
        if len(run) > 1 and Path(run[0]).with_name("pythonw.exe").exists():
            run[0] = str(Path(run[0]).with_name("pythonw.exe"))
        content = '@echo off\nstart "" ' + " ".join('"' + x + '"' for x in run) + " gui\n"
    else:
        if any(x in "".join(run) for x in "\\$" + chr(96)):
            raise ValueError("Invalid autostart path")
        content = (
            "[Desktop Entry]\nType=Application\nName=Mining Fleet\nTerminal=false\nExec="
            + " ".join('"' + x + '"' for x in run)
            + " gui\n"
        )
    with tempfile.NamedTemporaryFile(dir=f.parent, delete=False) as tmp:
        tmp.write(content.encode("mbcs" if fleet.WIN else "utf8"))
    try:
        Path(tmp.name).replace(f)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class Inventory(TypedDict):
    host: str
    os: str
    arch: str
    kernel: str
    wsl: bool
    cards: list[dict]
    app: bool
    mining: bool
    legacy: bool
    group: dict
    managed: list[str]
    boot: str
    source: bool
    pascal_ready: bool
    config: dict | None
    fingerprint: str
    temp: NotRequired[int]


def inventory() -> Inventory:
    legacy = not fleet.WIN and bool(fleet.read("legacy.json", {}).get("managed"))
    gpu = sorted(cards(), key=lambda card: card["bus"])
    if len({card["bus"] for card in gpu}) != len(gpu):
        raise ValueError("Ambiguous GPU identity. Refresh the inventory.")
    guards = drivers.guards() if not fleet.WIN else []
    managed = [
        g["bus"]
        for g in gpu
        if g["code"] == "2182"
        and g["vendor"] == "10de"
        and (
            ("nvdriver-pr184-tu116" in guards and g["bus"] == "0000:02:00.0")
            or (
                "nvdriver-pr184" in guards
                and len([x for x in gpu if x["vendor"] == "10de"]) == 1
            )
        )
    ]
    info = Inventory(
        fingerprint="",
        host=socket.gethostname(),
        os=platform.system(),
        arch=platform.machine().lower(),
        kernel=platform.release(),
        wsl="microsoft" in platform.release().lower(),
        cards=gpu,
        app=app_path().is_file(),
        mining=fleet.autopath().exists(),
        legacy=legacy,
        group=fleet.group_status(),
        managed=managed,
        boot="nvidia" if drivers.MARKER.exists() else "nvidia_rs",
        source=gp102.OBJ.is_file()
        or (fleet.HOME / "firmware-source/nv-kernel.o_binary").is_file(),
        pascal_ready=False,
        config=None,
    )
    if not info["managed"]:
        info["boot"] = "nvidia"
    if info["os"] == "Linux" and gp102.select(drivers.bindings()):
        info["pascal_ready"] = gp102.ready(drivers.run)
    if legacy:
        info["mining"] = (
            sp.run(
                [releases.system_tool("systemctl"), "is-enabled", "--quiet", SERVICE],
                timeout=6,
                env=releases.clean_environment(),
                stdin=sp.DEVNULL,
                check=False,
            ).returncode
            == 0
        )
        info["temp"] = legacy_temp()
    else:
        info["config"] = fleet.config() if fleet.read("config.json") else dict(fleet.EXAMPLE)
    info["fingerprint"] = hashlib.sha256(
        json.dumps(
            {k: v for k, v in info.items() if k != "fingerprint"}, sort_keys=True
        ).encode()
    ).hexdigest()
    return info


def legacy_temp(old=None, new=None):
    # Only this one key crosses the privilege boundary. Preserve the other local settings.
    args = [] if old is None else [str(old), str(new)]
    return json.loads(
        drivers.run("sudo", "-n", "/usr/bin/python3", "-I", "-c", drivers.LEGACY_TEMP, *args)
    )


def authorize(group, request):
    if not group and (request.get("master") or request.get("revision") is not None):
        raise ValueError("Controller no longer available.")
    if group and (
        not group.get("master")
        or request.get("master") != group["master"]
        or type(group.get("revision")) is not int
        or group["revision"] <= 0
        or type(request.get("revision")) is not int
        or request.get("revision") != group["revision"]
    ):
        raise ValueError("Controller or revision changed. Reload settings.")


def current_group():
    config = fleet.read("cluster.json")
    if config is None:
        return {}
    if not isinstance(config, dict) or not config:
        raise ValueError("Missing controller configuration.")
    group = fleet.synchronize()
    if not group or not group.get("master"):
        raise ValueError("Controller unavailable.")
    return group


def execute(data, local=False):
    current = current_group()
    authorize(current, data)
    info = inventory()
    if info["fingerprint"] != data.get("fingerprint"):
        raise ValueError("Device or settings changed. Reload.")
    if data["task"] == "install":
        c = next((g for g in info["cards"] if g["bus"] == data["bus"]), None)
        keys = data["keys"]
        if (
            not c
            or not isinstance(keys, list)
            or not keys
            or not all(isinstance(x, str) and x in INDEX for x in keys)
            or len(set(keys)) != len(keys)
        ):
            raise ValueError("GPU or selection missing")
        for k in keys:
            if (
                k not in INDEX
                or reason(INDEX[k], c, info)
                or method(INDEX[k], info) == "Manual"
                or any(conflicts(k, j) for j in keys)
            ):
                raise ValueError("Option unavailable or conflicting")
        results = []
        for k in sorted(keys, key=lambda x: (x == "curve" and fleet.WIN, x == "rs")):
            try:
                if current:
                    authorize(fleet.synchronize(), data)
                if k == "rs":
                    answer = fleet.action("driver-install")["Installation"]
                else:
                    answer = portable(k, info["os"], local)
                results.append(INDEX[k]["name"] + " · " + answer)
            except Exception as exc:
                raise RuntimeError("\n".join(results + [k + " aborted · " + str(exc)])) from exc
        return "\n".join(results)
    if data["task"] == "configure" and not info["legacy"]:
        cfg = data["config"]
        previous = info["config"]
        if previous is None:
            raise ValueError("Missing device configuration")
        if current and not local and any(cfg[k] != previous[k] for k in fleet.syncmesh.FIELDS):
            raise ValueError("Edit shared settings on the controller")
        return str(fleet.configure(cfg))
    if data["task"] != "apply":
        raise ValueError("Unknown task")
    app, mining, boot = data["app"], data["mining"], data["boot"]
    if type(app) is not bool or type(mining) is not bool or boot not in ("nvidia", "nvidia_rs"):
        raise ValueError("Invalid selection")
    if type(data.get("reboot", False)) is not bool:
        raise ValueError("Invalid restart request")
    switch = boot != info["boot"]
    if switch:
        if (
            info["os"] != "Linux"
            or len(info["managed"]) != 1
            or data.get("bus") != info["managed"][0]
        ):
            raise ValueError("No managed switching for this GPU")
        if not drivers.run("modinfo", "-F", "version", "nvidia") or (
            boot == "nvidia_rs" and not drivers.ready()
        ):
            raise ValueError("Prepare the driver first")
    if data.get("reboot") and not switch:
        raise ValueError("No driver switch")
    temp = data.get("temp")
    previous_temp = info.get("temp")
    if info["legacy"] and previous_temp is None:
        raise ValueError("Missing legacy cutoff")
    if info["legacy"] and temp != previous_temp:
        if (
            type(temp) is not int
            or type(previous_temp) is not int
            or not 60 <= temp <= min(80, previous_temp)
        ):
            raise ValueError("Only lower cutoff temperatures of at least 60 °C are allowed")
        legacy_temp(previous_temp, temp)
    if app != info["app"]:
        app_start(app)
    if mining != info["mining"]:
        if info["legacy"]:
            drivers.run("sudo", "-n", "systemctl", "enable" if mining else "disable", SERVICE)
        else:
            fleet.autostart(mining)
    if switch:
        if boot == "nvidia":
            fleet.action("driver-stock")
        else:
            drivers.run("sudo", "-n", "unlink", drivers.MARKER)
    after = inventory()
    if (after["app"], after["mining"], after["boot"]) != (app, mining, boot) or (
        info["legacy"] and after.get("temp") != temp
    ):
        raise RuntimeError("Settings applied partially. Reload status.")
    if switch and data.get("reboot"):
        drivers.run("sudo", "-n", "shutdown", "-r", "+1", "Mining Fleet")
        return "Saved · restart requested in one minute. Check active binding afterwards."
    return (
        "Saved · driver switch on next boot" if switch else "Saved · running miners unchanged"
    )


def send(host, task, info=None, **kw):
    import devices

    local = host is None
    if task == "read":
        return inventory() if local else devices.remote(host, "settings-read")
    group = current_group()
    if group and group["role"] != "Master":
        raise ValueError("Only the current controller can send changes.")
    if info is None:
        raise ValueError("Device snapshot required")
    authorize(info["group"], group)
    req = dict(
        task=task,
        fingerprint=info["fingerprint"],
        master=group.get("master"),
        revision=group.get("revision"),
        **kw,
    )
    if local:
        with fleet.lock("settings"):
            return execute(req, True)
    return devices.remote(host, "settings-apply", req)
