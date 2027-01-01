"""Reproducible GP102 build and firmware for the supported Linux profile."""

import hashlib
import platform
import shutil
import tempfile
from pathlib import Path

import nvguard

REV = "fe271bee756bcda446bf0e07afb1d43bedee7b29"
REPO = "https://github.com/nvdriver/nvdriver.git"
VERSION = "580.178.04"
BASE = Path("/opt/nvdriver-gp102") / REV[:12] / platform.release()
OBJ = Path("/usr/src") / ("nvidia-" + VERSION) / "nvidia/nv-kernel.o_binary"
GSP = Path("/lib/firmware/nvidia") / VERSION / "gsp_tu10x.bin"
FW_HASH = "7fc2862f51898adc6078f826d5abfc454803814542967d619848401e7e4eb693"
SESSION = Path(__file__).with_name("gp102_session.py")
LAUNCH = "rmapi_namespace_launcher.py"


HASH106 = "ba38fceff923acecaf7c0121d5192ef7d0fc3954ba838695ea1ddb60b52ae614"


def chip(rows):
    if any(r["GPU"] == "GTX 1060 6GB" for r in rows):
        return "gp106"
    return "gp102"


def directory(rows):
    return BASE if chip(rows) == "gp102" else BASE / "gp106"


def select(rows):
    return any(r["GPU"] in ("GTX 1080 Ti", "GTX 1060 6GB") for r in rows)


def firmware_hash(root):
    h = hashlib.sha256()
    for f in sorted(root.rglob("*"), key=lambda f: f.as_posix()):
        if f.is_symlink():
            raise ValueError("Firmware contains a symlink")
        if f.is_file():
            h.update(f"{nvguard.sha(f)}  ./{f.relative_to(root).as_posix()}\n".encode())
    return h.hexdigest()


def check_userspace(rows, run):
    v = run("modinfo", "-F", "version", "nvidia")
    if chip(rows) == "gp106" and [
        r["GPU"] for r in rows if r["GPU"].startswith(("GTX", "10de:"))
    ] != ["GTX 1060 6GB"]:
        raise ValueError("GP106 tested only as the sole NVIDIA card")
    if v != VERSION and not (chip(rows) == "gp106" and v == "580.196.07"):
        raise ValueError("NVIDIA 580.178.04 required as fallback driver")
    versions = run("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader")
    if set(versions.splitlines()) != {v}:
        raise ValueError("Driver and loaded NVIDIA libraries differ")
    if any(r["GPU"] == "GTX 1660 Ti" for r in rows):
        if (
            not GSP.is_file()
            or nvguard.sha(GSP)
            != "369602eb3c63a398c0532052317938389a3d29e0f5660179dd15b47cda177df2"
        ):
            raise ValueError("Matching NVIDIA firmware package with gsp_tu10x.bin missing")


def extract(tools, out, obj, run, family="gp102"):
    if (
        not obj.is_file()
        or nvguard.sha(obj)
        != "5269a23ffba19a17fe16f076463e7ad4151254659441d1711bee6c6221ff6f4b"
    ):
        raise ValueError(
            "Missing or mismatched proprietary NVIDIA 580.178.04 kernel source package: "
            + str(obj)
        )
    fw = out / "nvidia-rs" / VERSION
    fw.mkdir(parents=True)
    for fam in ("gp10x", "gp104-runtime", "gp107-acr", "gp107-pmu", "gp107-nvenc"):
        opts = ["--" + fam] if fam.startswith("gp107") else ["--family", fam]
        run(
            "python3",
            "-B",
            tools / "extract_gv100_firmware.py",
            "--rm-object",
            obj,
            *opts,
            "--out",
            fw / (fam + ".fw"),
            "--manifest",
            out.parent / (fam + ".json"),
            timeout=90,
        )
    run(
        "python3",
        "-B",
        tools / "extract_gp10x_gr_firmware.py",
        "--chip",
        family,
        "--rm-object",
        obj,
        "--out",
        out,
        timeout=90,
    )
    if firmware_hash(out) != (HASH106 if family == "gp106" else FW_HASH):
        raise ValueError("Incomplete or mismatched Pascal firmware")


def ready(run, rows=None):
    if rows is None:
        import drivers

        rows = drivers.bindings()
    base = directory(rows)
    expected = HASH106 if chip(rows) == "gp106" else FW_HASH
    try:
        return (
            (base / "SOURCE").read_text().splitlines()
            == [REV, nvguard.sha(base / "nvidia_rs.ko")]
            and nvguard.sha(base / LAUNCH)
            == nvguard.FIXES["00666552b7d841739785321732b0c8c7496aa13dd83f3810243c9fb11c83d803"]
            and nvguard.sha(base / SESSION.name) == nvguard.sha(SESSION)
            and firmware_hash(base / "fw") == expected
            and run("modinfo", "-F", "vermagic", base / "nvidia_rs.ko").split()[0]
            == platform.release()
        )
    except (OSError, IndexError, RuntimeError, ValueError):
        return False


def stage(work, binary, tools, run, rows):
    base = directory(rows)
    if run("modinfo", "-F", "vermagic", binary).split()[0] != platform.release():
        raise ValueError("Wrong kernel")
    if "gp10x_fan_pmu:" not in run("modinfo", "-p", binary):
        raise ValueError("GP102 module parameters missing")
    launcher = nvguard.fixed(tools / LAUNCH, work / LAUNCH)
    files = [(binary, "nvidia_rs.ko"), (launcher, LAUNCH), (SESSION, SESSION.name)]
    files.extend((f, f.relative_to(work)) for f in (work / "fw").rglob("*") if f.is_file())
    if firmware_hash(work / "fw") != (HASH106 if chip(rows) == "gp106" else FW_HASH):
        raise ValueError("Firmware verification failed")
    source = work / "SOURCE"
    source.write_text(REV + "\n" + nvguard.sha(binary) + "\n")
    for src, name in files + [(source, "SOURCE")]:
        nvguard.install(src, base / name, run)
    if not ready(run, rows):
        raise RuntimeError("Installation verification failed")


def install(rows, run, preflight):
    if ready(run, rows):
        return "Pascal fix and firmware already prepared"
    check_userspace(rows, run)
    obj = (
        OBJ
        if OBJ.is_file()
        else Path.home() / ".mining-suite" / "firmware-source" / "nv-kernel.o_binary"
    )
    if not obj.is_file():
        raise ValueError("NVIDIA 580.178.04 missing as a local firmware source. See README")
    preflight()
    if not shutil.which("git") or not shutil.which("patch"):
        raise ValueError("git and patch are required")
    with tempfile.TemporaryDirectory(dir=Path.home(), prefix=".gp102-") as tmp:
        work = Path(tmp)
        root = work / "nvdriver"
        run("git", "init", "-q", root)
        run("git", "fetch", "--depth=1", "--no-tags", REPO, REV, cwd=root, timeout=240)
        if run("git", "rev-parse", "FETCH_HEAD", cwd=root) != REV:
            raise RuntimeError("Incorrect source revision")
        run("git", "checkout", "--detach", REV, cwd=root, timeout=90)
        extract(root / "tools", work / "fw", obj, run, chip(rows))
        run("nice", "-n", "12", "make", "-j3", "modules", cwd=root, timeout=1800)
        stage(work, root / "kernel-open/nvidia_rs.ko", root / "tools", run, rows)
    return "PR #2180 and firmware installed. Activate separately for one session."
