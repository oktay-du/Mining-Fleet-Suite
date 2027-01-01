"""Read the real per-function Linux binding. Stage a pinned module without changing it."""

import hashlib
import os
import platform
import re
import shutil
import subprocess as sp
import tarfile
import tempfile
from pathlib import Path

import gp102
import nvguard
import releases

BASE = Path("/opt/nvdriver-v0.4.0")
MARKER = Path("/etc/nvdriver-fleet/use-stock")
COMMIT = "84225abe7d4097cf51fb43c7fbe33441f9d38603"
DIGEST = "188ebf89fdc1e47640168727f75bb9bc9685b9c6523b61c489ae9a43a00ed375"
URL = "https://codeload.github.com/nvdriver/nvdriver/tar.gz/" + COMMIT
PROJECTS = {
    "NVIDIA USB patch · Project": "https://github.com/physicsdolphin/nv-uefi-unlocker",
    "Windows status monitor": "https://github.com/tijo95/nvunlock-tray",
    "Separate Windows driver": "https://github.com/nvdriver/nvdriver-windows",
}
ACTIONS = ("driver-status", "driver-install", "driver-stock")


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def bindings(root=Path("/sys/bus/pci/devices")):
    result = []
    for d in sorted(root.iterdir()):
        if not read(d / "class").startswith("0x03"):
            continue
        vid = read(d / "vendor")[2:]
        did = read(d / "device")[2:]
        alias = {
            ("10de", "2182"): "GTX 1660 Ti",
            ("10de", "1b06"): "GTX 1080 Ti",
            ("10de", "1c03"): "GTX 1060 6GB",
        }.get((vid, did), vid + ":" + did)
        drv = d / "driver"
        result.append(
            {
                "PCI": d.name,
                "GPU": alias,
                "Driver": drv.resolve().name
                if drv.is_symlink() and drv.exists()
                else "unbound",
            }
        )
    return result


LEGACY_TEMP = """import json,os,sys,tempfile,pathlib,stat
f=pathlib.Path('/etc/mining/config.json')
s=f.lstat()
if not stat.S_ISREG(s.st_mode):raise ValueError('File type')
raw=f.read_bytes()
obj=json.loads(raw)
cur=obj.get('gpu_temperature_stop')
if len(sys.argv)>1:
    old,new=map(int,sys.argv[1:])
    if cur!=old or not 60<=new<=min(80,old):raise ValueError('Check the limit')
    obj['gpu_temperature_stop']=new
    with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as tmp:
        tmp.write((json.dumps(obj,indent=2)+'\\n').encode())
        os.fchown(tmp.fileno(),s.st_uid,s.st_gid)
        os.fchmod(tmp.fileno(),stat.S_IMODE(s.st_mode))
    try:
        if raw!=f.read_bytes():raise ValueError('Configuration changed')
        os.replace(tmp.name,f)
    finally:
        pathlib.Path(tmp.name).unlink(missing_ok=True)
print(json.dumps(cur))"""


def validate_privileged(command):
    if command[:2] != ["sudo", "-n"] or len(command) < 3:
        raise ValueError("Non-interactive sudo required")
    tool, *args = command[2:]
    if (tool, *args) in {
        ("true",),
        ("unlink", str(MARKER)),
        ("shutdown", "-r", "+1", "Mining Fleet"),
        ("systemctl", "daemon-reload"),
        ("systemctl", "enable", "--now", nvguard.UNIT + ".timer"),
        ("systemctl", "enable", "mining-fleet-boot.service"),
        ("systemctl", "disable", "mining-fleet-boot.service"),
        ("install", "-D", "-m", "0644", "/dev/null", str(MARKER)),
    }:
        if tool in ("install", "unlink"):
            releases.reject_links(MARKER)
        return
    if tool == "/usr/bin/python3" and args[:3] == ["-I", "-c", LEGACY_TEMP]:
        if len(args) == 3 or (
            len(args) == 5
            and all(re.fullmatch("[0-9]{2,3}", v) for v in args[3:])
            and 60 <= int(args[4]) <= min(80, int(args[3]))
        ):
            return
    if (
        tool == "/usr/sbin/logrotate"
        and len(args) == 2
        and args[0] == "--debug"
        and releases.checked_file(Path(args[1])) == nvguard.BOUNDED
    ):
        return
    if (
        tool == "install"
        and len(args) == 5
        and args[:2] == ["-D", "-m"]
        and args[2] in ("0644", "0755")
    ):
        src, tmp = map(Path, args[-2:])
        releases.checked_file(src)
        match = re.fullmatch(r"[.](.+)[.][0-9a-f]{32}[.]new", tmp.name)
        if not match or tmp.exists():
            raise ValueError("Invalid staging target")
        dest = tmp.with_name(match[1])
    elif tool == "mv" and len(args) == 3 and args[0] == "-fT":
        tmp, dest = map(Path, args[1:])
        if tmp.parent != dest.parent or not re.fullmatch(
            r"[.]" + re.escape(dest.name) + r"[.][0-9a-f]{32}[.]new", tmp.name
        ):
            raise ValueError("Invalid staging source")
        releases.trusted_root(tmp)
    else:
        raise ValueError("Unsupported privileged command")
    releases.reject_links(tmp)
    releases.reject_links(dest)
    if not (
        any(
            dest.is_relative_to(folder)
            for folder in (BASE, gp102.BASE, Path("/var/lib/mining-suite/rollback"))
        )
        or dest
        in (
            Path("/etc/logrotate.d/rsyslog"),
            Path("/etc/systemd/system/mining-suite-logrotate.service"),
            Path("/etc/systemd/system/mining-suite-logrotate.timer"),
        )
    ):
        raise ValueError("Unapproved privileged destination")
    for parent in dest.parents:
        if parent.exists() and (parent.stat().st_uid != 0 or parent.stat().st_mode & 0o022):
            raise PermissionError("Insecure installation directory")


def run(*args, timeout=20, cwd=None):
    command = list(map(os.fspath, args))
    if not command or command[0] not in {
        "lspci",
        "nvidia-smi",
        "modinfo",
        "rustup",
        "sudo",
        "python3",
        "git",
        "nice",
        "findmnt",
        "systemctl",
    }:
        raise ValueError("Unsupported driver tool")
    if command[0] == "sudo":
        validate_privileged(command)
        command[2] = releases.system_tool(Path(command[2]).name)
    if command[0] == "nice":
        if command[1:4] != ["-n", "12", "make"]:
            raise ValueError("Unexpected build command")
        command[3] = releases.system_tool("make")
    env = releases.clean_environment()
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    cargo = Path.home() / ".cargo/bin"
    if os.name == "posix" and command[0] in ("rustup", "nice") and (cargo / "rustup").is_file():
        if any(
            p.stat().st_uid != os.getuid() or p.stat().st_mode & 0o022 or p.is_symlink()
            for p in (cargo / "rustup", cargo, cargo.parent, Path.home())
        ):
            raise PermissionError("Unsafe Rust toolchain")
        env["PATH"] += os.pathsep + str(cargo)
        command[0] = (
            str(cargo / "rustup") if command[0] == "rustup" else releases.system_tool("nice")
        )
    else:
        command[0] = releases.system_tool(command[0])
    r = sp.run(
        command,
        env=env,
        stdin=sp.DEVNULL,
        check=False,
        cwd=cwd,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
    )
    if r.returncode:
        raise RuntimeError(f"{args[0]} · " + (r.stderr or r.stdout)[-390:])
    return r.stdout.strip()


def module():
    return BASE / "lib/modules" / platform.release() / "nvidia_rs.ko"


def ready():
    return (
        COMMIT in read(BASE / "SOURCE").splitlines()
        and module().is_file()
        and (BASE / "tools/rmapi_namespace_launcher.py").is_file()
        and run("modinfo", "-F", "vermagic", module()).split()[0] == platform.release()
    )


def guards():
    return [
        n
        for n in ("nvdriver-pr184", "nvdriver-pr184-tu116")
        if "ConditionPathExists=!" + str(MARKER)
        in read(
            Path("/etc/systemd/system") / (n + ".service.d") / "95-stock-fallback.conf"
        ).splitlines()
    ]


def status():
    if platform.system() == "Windows":
        return {
            "NVIDIA": run(
                "nvidia-smi",
                "--query-gpu=pci.bus_id,name,driver_version",
                "--format=csv,noheader",
            ).splitlines()
            if shutil.which("nvidia-smi")
            else "nvidia-smi missing",
            "USB patch": "Status unavailable",
        }
    if platform.system() != "Linux":
        raise ValueError("Windows or Linux required")
    rows = bindings()
    return {
        "Devices": rows,
        "Profile": gp102.chip(rows).upper() + " · PR #2180"
        if gp102.select(rows)
        else "nvdriver 0.4.0",
        "Pascal with firmware": gp102.ready(run) if gp102.select(rows) else "not required",
        "Fix #3827 (0.4.0)": nvguard.protected(BASE / "tools" / gp102.LAUNCH),
        "NVIDIA": read(Path("/sys/module/nvidia/version")) or "inactive",
        "nvdriver 0.4.0 for " + platform.release(): "prepared"
        if ready()
        else "missing or different",
        "Boot profile": ("NVIDIA" if MARKER.exists() else "local test profile")
        if guards()
        else "managed by the system",
    }


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def preflight():
    if os.name != "posix" or os.geteuid() == 0 or platform.machine() != "x86_64":
        raise ValueError("Run as a regular Linux x64 user with sudo")
    if not Path("/lib/modules", platform.release(), "build").is_dir():
        raise ValueError("Matching kernel headers missing")
    for name in ("gcc", "make", "rustup", "modinfo", "sudo"):
        if not shutil.which(name):
            raise ValueError(name + " is missing")
    if not any(
        row.startswith("1.100.0") for row in run("rustup", "toolchain", "list").splitlines()
    ):
        raise ValueError("Rust 1.100.0 missing")
    run("sudo", "-n", "true")
    home = Path.home()
    if (
        shutil.disk_usage(home).free < 4 * 1024**3
        or os.statvfs(home).f_favail < 60000
        or shutil.disk_usage("/opt").free < 80 * 1024**2
    ):
        raise RuntimeError("Insufficient disk space or free inodes")
    if not shutil.which("patch"):
        raise ValueError("GNU patch missing")


def install():
    if platform.system() == "Linux":
        rows = bindings()
        if gp102.select(rows):
            return gp102.install(rows, run, preflight)
    target = BASE / "tools" / gp102.LAUNCH
    if ready():
        if target.is_file() and not nvguard.protected(target):
            nvguard.upgrade_legacy(target, run)
            if not nvguard.protected(target):
                raise ValueError("Unknown launcher. Check local changes")
            return "Existing launcher updated with fix #3827"
        return "Module already installed. No changes"
    preflight()
    with tempfile.TemporaryDirectory(dir=Path.home(), prefix=".nvbuild-") as tmp:
        work = Path(tmp)
        archive = work / "source.tar.gz"
        with releases.fetch(URL, timeout=60) as src, archive.open("xb") as out:
            while chunk := src.read(1024**2):
                if out.tell() + len(chunk) > releases.LIMIT:
                    raise ValueError("Driver archive too large")
                out.write(chunk)
        if digest(archive) != DIGEST:
            raise ValueError("Source archive mismatch")
        if not hasattr(tarfile, "data_filter"):
            raise ValueError("Python with safe TAR extraction required")
        with tarfile.open(archive) as tf:
            total = 0
            for index, entry in enumerate(tf):
                total += entry.size
                if (
                    index >= 50000
                    or total > 4 * releases.LIMIT
                    or not (entry.isdir() or entry.isfile())
                ):
                    raise ValueError("Unsafe driver archive")
                tf.extract(entry, work, filter="data")
        root = work / ("nvdriver-" + COMMIT)
        run("nice", "-n", "12", "make", "-j3", "modules", cwd=root, timeout=1200)
        binary = root / "kernel-open/nvidia_rs.ko"
        if run("modinfo", "-F", "vermagic", binary).split()[0] != platform.release():
            raise ValueError("Wrong kernel")
        (work / "SOURCE").write_text(URL + "\n" + COMMIT + "\n")
        files = [
            (binary, module()),
            (
                nvguard.fixed(root / "tools" / gp102.LAUNCH, work / gp102.LAUNCH),
                target,
            ),
            (work / "SOURCE", BASE / "SOURCE"),
        ]
        for src, dest in files:
            if dest == target and dest.is_file() and digest(dest) in nvguard.FIXES:
                continue
            if dest.exists() and digest(src) != digest(dest) and dest.name != "SOURCE":
                raise ValueError("Installation mismatch " + str(dest))
        for src, dest in files:
            nvguard.install(src, dest, run)
        if not ready():
            raise RuntimeError("Module verification failed")
    return "Prepared alongside the active driver. Binding and startup unchanged"


def action(cmd):
    if cmd == "driver-status":
        return status()
    if platform.system() != "Linux":
        raise ValueError("Linux only")
    if cmd == "driver-install":
        result = install()
        nvguard.upgrade_legacy(BASE / "tools" / gp102.LAUNCH, run)
        return {"Installation": result, "Log rotation": nvguard.log_guard(run), **status()}
    if cmd != "driver-stock":
        raise ValueError("Unknown action")
    if not guards() or not run("modinfo", "-F", "version", "nvidia"):
        raise ValueError("No managed NVIDIA fallback")
    if not MARKER.exists():
        run("sudo", "-n", "install", "-D", "-m", "0644", "/dev/null", MARKER)
    return {"On next boot": "NVIDIA", **status()}
