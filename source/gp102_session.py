"""Root-installed, opt-in GP102 session. No edits to initramfs or boot configuration."""

import ctypes as ct
import hashlib
import os
import platform
import re
import signal
import subprocess as sp
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PCI = Path("/sys/bus/pci/devices")
FW = Path("/sys/module/firmware_class/parameters/path")
PARAMS = [
    "driver_version=580.178.04",
    "gsp_abi=580",
    "runtime_engines=1",
    "uvm_sysfs_compat=1",
    "gp10x_fan_pmu=1",
    "gp10x_fan_curve=45:40,55:60,65:75,73:95",
    "gp10x_boost3=0",
    "gp10x_thermal_target_c=68",
    "gp10x_thermal_trip_c=74",
]


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def cards(root=PCI):
    rows = {}
    for d in sorted(root.glob("*")):
        if not (d / "class").is_file() or not (d / "class").read_text().startswith("0x03"):
            continue
        require(
            re.fullmatch(r"[0-9a-fA-F]{4}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[.][0-7]", d.name),
            "Unexpected PCI address",
        )
        if (d / "vendor").read_text().strip() == "0x10de":
            rows[d.name] = (d / "device").read_text().strip()
    require(
        sorted(rows.values()) in (["0x1c03"], ["0x1b06"], ["0x1b06", "0x2182"]),
        "Supported configurations are a 1060 6GB or a 1080 Ti with an optional 1660 Ti",
    )
    return rows


def launch_args(rows):
    args = []
    for i, bdf in enumerate(rows):
        args += ["--gpu-node", f"{i}=/dev/nvidia-rs-rmapi-gpu{i}", "--bdf", f"{i}={bdf}"]
    return args


def gp106_limit(bus, version, root):
    # Downstream #5078. Restrict the measured workaround to the exact board.
    if version != "580.196.07":
        return 6016
    device = root / bus
    require(
        (device / "vendor").read_text().strip() == "0x10de"
        and (device / "device").read_text().strip() == "0x1c03",
        "GPU changed before GP106 setup",
    )
    subsystem = tuple(
        (device / field).read_text().strip()
        for field in ("subsystem_vendor", "subsystem_device")
    )
    return 6000 if subsystem == ("0x19da", "0x1438") else 6016


def parameters(rows, version, root=PCI):
    if list(rows.values()) == ["0x1c03"]:
        require(version in ("580.178.04", "580.196.07"), "Check GP106 fallback")
        bus = next(iter(rows))
        limit = gp106_limit(bus, version, root)
        return [
            f"driver_version={version}",
            *PARAMS[1:4],
            f"vram_limit_mb_map={bus}={limit}",
        ]
    require(version == "580.178.04", "Check GP102 fallback")
    return PARAMS


def check_idle(rows):
    require(
        all(
            (PCI / b / "driver").resolve().name == "nvidia"
            and (PCI / b / "driver_override").read_text().strip() in ("", "(null)")
            for b in rows
        ),
        "Default NVIDIA binding without PCI override required",
    )
    require(not FW.read_text().strip(), "Custom firmware path active")
    require(not Path("/sys/module/nvidia_rs").exists(), "nvdriver already loaded")
    require(
        not Path("/proc/fb").read_text().strip()
        or Path("/proc/fb").read_text().strip() == "0 nvidia-drmdrmfb",
        "Another display output is active",
    )
    for name in ("display-manager", "mining-gpu", "mining-noise-fan"):
        require(not active(name), f"Stop {name} before testing")
    parameters(
        rows,
        sp.check_output(
            ["/usr/sbin/modinfo", "-F", "version", "nvidia"],
            text=True,
            timeout=10,
            stdin=sp.DEVNULL,
        ).strip(),
    )
    sig_path = Path("/sys/module/module/parameters/sig_enforce")
    if sig_path.exists():
        require(not sig_path.read_text().startswith("Y"), "Signed module required")
    lockdown = Path("/sys/kernel/security/lockdown")
    if lockdown.exists():
        require("[none]" in lockdown.read_text(), "Kernel lockdown active")


def active(unit):
    require(
        unit in ("display-manager", "mining-gpu", "mining-noise-fan", "nvidia-persistenced"),
        "Unknown unit",
    )
    return (
        sp.run(["/usr/bin/systemctl", "is-active", "--quiet", unit], timeout=8).returncode == 0
    )


def verify_installation(base):
    def sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    require(
        (base / "SOURCE").read_text().splitlines()
        == ["fe271bee756bcda446bf0e07afb1d43bedee7b29", sha(base / "nvidia_rs.ko")],
        "Module does not match installed revision",
    )
    require(
        sha(base / "rmapi_namespace_launcher.py")
        == "ecc135fe251a43bc082a53605742025c5eb6a1ff018986fbb501e81500601226",
        "Launcher integrity error",
    )
    firmware = base / "fw"
    digest = hashlib.sha256()
    for item in sorted(firmware.rglob("*"), key=lambda f: f.as_posix()):
        info = item.lstat()
        require(
            not item.is_symlink() and info.st_uid == 0 and not info.st_mode & 0o022,
            "Unsafe firmware path",
        )
        if item.is_file():
            digest.update(f"{sha(item)}  ./{item.relative_to(firmware).as_posix()}\n".encode())
    expected = (
        "ba38fceff923acecaf7c0121d5192ef7d0fc3954ba838695ea1ddb60b52ae614"
        if base.name == "gp106"
        else "7fc2862f51898adc6078f826d5abfc454803814542967d619848401e7e4eb693"
    )
    require(digest.hexdigest() == expected, "Firmware integrity error")


def runner_groups(uid, gid, groups):
    require(uid > 0 and gid > 0 and 0 not in groups, "Refusing privileged runner groups")
    return groups


def supervise(rows, uid, runner, token):
    if os.name != "posix" or not sys.platform.startswith("linux"):
        raise OSError("Linux only")
    import pwd

    user = pwd.getpwuid(uid)
    lib = ct.CDLL("libnvidia-ml.so.1")

    def nv(name, *args):
        result = getattr(lib, "nvml" + name)(*args)
        require(not result, f"NVML {name}: {result}")

    nv("Init_v2")
    try:
        devices = []
        for idx, (bdf, device) in enumerate(rows.items()):
            h, name = ct.c_void_p(), ct.create_string_buffer(96)
            nv("DeviceGetHandleByIndex_v2", idx, ct.byref(h))
            nv("DeviceGetName", h, name, len(name))
            require(
                {"0x1b06": b"1080 Ti", "0x1c03": b"1060 6GB", "0x2182": b"1660 Ti"}[device]
                in name.value,
                "Incorrect GPU order",
            )
            by_bus = ct.c_void_p()
            nv("DeviceGetHandleByPciBusId_v2", bdf.encode(), ct.byref(by_bus))
            require(h.value == by_bus.value, "Incorrect GPU mapping")
            if device == "0x2182":
                nv("DeviceSetPowerManagementLimit", h, 70000)
                limit = ct.c_uint()
                nv("DeviceGetPowerManagementLimit", h, ct.byref(limit))
                require(limit.value == 70000, "70 W limit not confirmed")
                fans = ct.c_uint()
                nv("DeviceGetNumFans", h, ct.byref(fans))
                for fan in range(fans.value):
                    nv("DeviceSetFanSpeed_v2", h, fan, 85)
            devices.append(h)

        def temperatures():
            for h in devices:
                t = ct.c_uint()
                nv("DeviceGetTemperature", h, 0, ct.byref(t))
                require(0 < t.value < 75, f"Temperature limit or sensor error ({t.value} °C)")

        temperatures()
        if "0x1c03" in rows.values():
            cuda = ct.CDLL("libcuda.so.1")
            ctx = ct.c_void_p()
            require(
                cuda.cuInit(0) == 0 and cuda.cuCtxCreate_v2(ct.byref(ctx), 0, 0) == 0,
                "Missing GP106 CUDA context",
            )
            require(cuda.cuCtxDestroy_v2(ctx) == 0, "GP106 CUDA context blocked")
        env = dict(
            PATH="/usr/local/bin:/usr/bin:/bin",
            HOME=user.pw_dir,
            USER=user.pw_name,
            LOGNAME=user.pw_name,
            LANG="C.UTF-8",
        )
        proc = sp.Popen(
            ["/usr/bin/python3", runner, "run", token],
            cwd=user.pw_dir,
            env=env,
            user=uid,
            group=user.pw_gid,
            extra_groups=runner_groups(
                uid, user.pw_gid, os.getgrouplist(user.pw_name, user.pw_gid)
            ),
            umask=0o077,
            stdin=sp.DEVNULL,
            start_new_session=True,
        )
        try:
            while proc.poll() is None:
                temperatures()
                time.sleep(1)
            require(proc.returncode == 0, "Runner failed")
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(5)
                except sp.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
    finally:
        nv("Shutdown")


def recovery_commands(mods, caps):
    allowed = {"nvidia_drm", "nvidia_modeset", "nvidia_uvm", "nvidia"}
    require(set(mods) <= allowed, "Unexpected module")
    commands = {
        ("/usr/sbin/rmmod", "nvidia_rs"),
        ("/usr/bin/systemctl", "start", "nvidia-persistenced"),
    }
    commands.update(("/usr/sbin/modprobe", m) for m in mods)
    for bus, limit in caps.items():
        require(
            re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}[.][0-7]", bus)
            and re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]+)?", limit)
            and float(limit) > 0,
            "Invalid recovery parameters",
        )
        commands.add(("/usr/bin/nvidia-smi", "-i", bus, "-pl", limit))
    return commands


def switch(uid, runner, token):
    if os.name != "posix" or not sys.platform.startswith("linux"):
        raise OSError("Linux only")
    import fcntl

    with open("/run/mining-gp102.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _switch_locked(uid, runner, token)


def _switch_locked(uid, runner, token):
    rows = cards()
    check_idle(rows)
    require(
        (HERE.name == "gp106") == ("0x1c03" in rows.values()),
        "Firmware incompatible with device",
    )
    options = parameters(rows, Path("/sys/module/nvidia/version").read_text().strip())
    caps = {}
    for bus in rows:
        limit = sp.check_output(
            [
                "/usr/bin/nvidia-smi",
                "-i",
                bus,
                "--query-gpu=power.limit",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=10,
        ).strip()
        require(
            re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]+)?", limit) and float(limit) > 0,
            "Power limit unreadable",
        )
        caps[bus] = limit
    vt = Path("/sys/class/vtconsole/vtcon1/bind")
    fb = bool(Path("/proc/fb").read_text().strip())
    if fb:
        require(
            vt.read_text().strip() == "1"
            and "frame buffer" in (vt.parent / "name").read_text(),
            "Unknown text console",
        )
    daemon = active("nvidia-persistenced")
    mods = [
        m
        for m in ("nvidia_drm", "nvidia_modeset", "nvidia_uvm", "nvidia")
        if Path("/sys/module", m).exists()
    ]
    path = Path("/run/modprobe.d/mining-gp102.conf")
    path.parent.mkdir(exist_ok=True)
    policy = {b: (PCI / b / "power/control").read_text() for b in rows}
    recovery = recovery_commands(mods, caps)
    with path.open("x") as f:
        f.write("install nvidia /bin/false\ninstall nvidia_uvm /bin/false\n")
    try:
        if daemon:
            sp.run(
                ["/usr/bin/systemctl", "stop", "nvidia-persistenced"], check=True, timeout=20
            )
        nodes = [
            str(p)
            for g in ("nvidia*", "fb*", "dri/card*", "dri/renderD*")
            for p in Path("/dev").glob(g)
            if p.is_char_device()
        ]
        require(
            nodes and sp.run(["/usr/bin/fuser", *nodes], timeout=10).returncode == 1,
            "GPU busy. Stop clients before switching",
        )
        for b in rows:
            (PCI / b / "power/control").write_text("on\n")
            (PCI / b / "driver_override").write_text("nvidia_rs\n")
        if fb:
            vt.write_text("0\n")
        for m in mods:
            sp.run(["/usr/sbin/rmmod", m], check=True, timeout=30)
        FW.write_text(str(HERE / "fw") + "\n")
        sp.run(
            [
                "/usr/sbin/insmod",
                HERE / "nvidia_rs.ko",
                "pci_target=" + ",".join(rows),
                *options,
            ],
            check=True,
            timeout=90,
        )
        sp.run(["/usr/bin/udevadm", "settle", "--timeout=8"], check=True, timeout=12)
        require(
            all((PCI / b / "driver").resolve().name == "nvidia_rs" for b in rows),
            "Some cards are unbound",
        )
        sp.run(
            [
                "/usr/bin/python3",
                "-I",
                HERE / "rmapi_namespace_launcher.py",
                *launch_args(rows),
                "--",
                "/usr/bin/python3",
                "-I",
                __file__,
                "supervise",
                str(uid),
                runner,
                token,
            ],
            check=True,
        )
    finally:
        failures = []

        def attempt(fn, *args):
            try:
                fn(*args)
            except Exception as exc:
                failures.append(str(exc))

        def cmd(*args):
            require(args in recovery, "Unexpected recovery command")
            sp.run(args, check=True, timeout=55)

        if Path("/sys/module/nvidia_rs").exists():
            for b in rows:
                d = PCI / b / "driver"
                if d.resolve().name == "nvidia_rs":
                    attempt((d / "unbind").write_text, b + "\n")
            attempt(cmd, "/usr/sbin/rmmod", "nvidia_rs")
        attempt(FW.write_text, "\n")
        attempt(path.unlink)
        for b in rows:
            attempt((PCI / b / "driver_override").write_text, "\n")
            attempt((PCI / b / "power/control").write_text, policy[b])
        for m in reversed(mods):
            attempt(cmd, "/usr/sbin/modprobe", m)
        for bus, limit in caps.items():
            attempt(cmd, "/usr/bin/nvidia-smi", "-i", bus, "-pl", limit)
        if fb and vt.exists():
            attempt(vt.write_text, "1\n")
        if daemon:
            attempt(cmd, "/usr/bin/systemctl", "start", "nvidia-persistenced")
        require(
            not failures and all((PCI / b / "driver").resolve().name == "nvidia" for b in rows),
            "Check NVIDIA recovery: " + str(failures),
        )


def main():
    """Validate the full invocation before dispatching either supported mode."""
    if os.name != "posix" or not sys.platform.startswith("linux"):
        raise OSError("Linux only")
    for key in tuple(os.environ):
        if key.startswith(("LD_", "PYTHON", "SYSTEMD_", "KMOD_", "MODPROBE_")):
            del os.environ[key]
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    mode, raw_uid, script, run_id = sys.argv[1:]
    require(
        platform.system() == "Linux"
        and os.geteuid() == 0
        and int(raw_uid) > 0
        and os.environ.get("SUDO_UID") == raw_uid
        and re.fullmatch("[a-f0-9]{32}", run_id),
        "Start the session through the app",
    )
    require(
        mode in {"switch", "supervise"}
        and Path(script).is_absolute()
        and Path(script).name == "fleet.py",
        "Invalid runner",
    )
    require(HERE.is_relative_to("/opt/nvdriver-gp102"), "Unexpected installation")
    for item in (
        HERE,
        *HERE.parents,
        Path(__file__),
        HERE / "nvidia_rs.ko",
        HERE / "rmapi_namespace_launcher.py",
        HERE / "fw",
        HERE / "SOURCE",
    ):
        st = item.lstat()
        require(
            not item.is_symlink() and st.st_uid == 0 and not st.st_mode & 0o022,
            "Untrusted helper installation",
        )
    verify_installation(HERE)
    if mode == "supervise":
        supervise(cards(), int(raw_uid), script, run_id)
    else:
        switch(int(raw_uid), script, run_id)


if __name__ == "__main__":
    main()
