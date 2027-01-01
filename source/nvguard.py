"""Pin the namespace fix for both supported launcher revisions."""

import hashlib
import secrets
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

import releases

PATCH = Path(__file__).with_name("rmapi-3827.patch")
FIXES = {
    "49d03829e75d0b5a84ee750a21b343549925ed7f0de22e1fcbd9484e451cb248": "bda26775f383210a4d95a9bbc255a05c42af396c8b003a06a7126723e1926790",
    "00666552b7d841739785321732b0c8c7496aa13dd83f3810243c9fb11c83d803": "ecc135fe251a43bc082a53605742025c5eb6a1ff018986fbb501e81500601226",
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def protected(launcher):
    return launcher.is_file() and sha(launcher) in FIXES.values()


def fixed(launcher, out):
    """v0.4 has different context lines. Pin BOTH the input and the patched output."""
    expected = FIXES.get(sha(launcher))
    if (
        not expected
        or sha(PATCH) != "825e5c93691d480f7efe44db84212283f47bd8ea798b5466aa805afa76e0dd8c"
    ):
        raise ValueError("Unknown launcher or mismatched patch #3827")
    releases.reject_links(launcher)
    releases.reject_links(out)
    if out.exists() or out.parent.stat().st_mode & 0o022:
        raise PermissionError("Expected new output in a private staging directory")
    sp.run(
        [
            releases.system_tool("patch"),
            "--batch",
            "--fuzz=1",
            "-o",
            out,
            launcher,
            "-i",
            PATCH,
        ],
        check=True,
        capture_output=True,
        env=releases.clean_environment(),
        stdin=sp.DEVNULL,
        cwd=out.parent,
        timeout=15,
    )
    if releases.checked_file(out) != expected:
        raise ValueError("Launcher checksum mismatch after patch #3827")
    sp.run(
        [releases.system_tool("python3"), "-I", out, "--self-check"],
        check=True,
        capture_output=True,
        env=releases.clean_environment(),
        stdin=sp.DEVNULL,
        cwd=out.parent,
        timeout=15,
    )
    return out


def repair(launcher, run):
    if protected(launcher):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        src = fixed(launcher, Path(tmp) / "launcher.py")
        install(src, launcher, run)
    return True


def install(src, dest, run, mode="0644"):
    releases.reject_links(dest)
    if dest.is_symlink():
        raise ValueError("Unexpected symlink " + str(dest))
    if dest.is_file() and sha(dest) == sha(src):
        return
    tmp = dest.with_name("." + dest.name + "." + secrets.token_hex(16) + ".new")
    run("sudo", "-n", "install", "-D", "-m", mode, src, tmp)
    if sha(src) != sha(tmp):
        raise RuntimeError("Copy failed")
    run("sudo", "-n", "mv", "-fT", tmp, dest)


# Only these exact Ubuntu rules on small RAM-backed log volumes are managed.
DEFAULT = "1e493ae5151c429d214d2f43e69da4431e6293abf755a7b3d367f7180f3f005e"
BOUNDED = "3f2deb8b581aed3662a8c1c7e28b72a3ef877888cd7c4d0fd295fecc1ceb72fd"
LEGACY = "ebd0fc4eb08a1ecddb1b56cacc9d8e61f01889b1210ec622e623367f0b91a70f"
UNIT = "mining-suite-logrotate"
SERVICE = """[Unit]
Description=Check Ubuntu rsyslog file sizes on a small log volume
ConditionPathIsMountPoint=/var/log
[Service]
Type=oneshot
ExecStart=/usr/sbin/logrotate /etc/logrotate.d/rsyslog
"""
TIMER = """[Unit]
Description=Check rsyslog size limits every five minutes
[Timer]
OnBootSec=5min
OnUnitActiveSec=5min
AccuracySec=15s
[Install]
WantedBy=timers.target
"""


def bounded_rules(s):
    return (
        s.replace("{\n", "{\n    su root adm\n    create\n")
        .replace("\tweekly", "\tdaily\n\tmaxsize 6M")
        .replace("\tdelaycompress", "\tnodelaycompress")
    )


def backup(path, run):
    dest = Path("/var/lib/mining-suite/rollback") / (path.name + "-" + sha(path)[:12])
    if not dest.exists():
        install(path, dest, run)
    if sha(dest) != sha(path):
        raise RuntimeError("Backup mismatch")


def upgrade_legacy(launcher, run):
    if not launcher.is_file() or sha(launcher) not in (*FIXES, *FIXES.values()):
        return
    if not protected(launcher):
        backup(launcher, run)
        repair(launcher, run)
    wrapper = launcher.with_name("managed-run")
    if wrapper.is_file() and sha(wrapper) == LEGACY:
        backup(wrapper, run)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "managed-run"
            p.write_text(
                '#!/bin/sh\nexec /usr/bin/python3 -I /opt/nvdriver-v0.4.0/tools/rmapi_namespace_launcher.py "$@"\n'
            )
            install(p, wrapper, run, "0755")


def log_guard(run):
    rules = Path("/etc/logrotate.d/rsyslog")
    if (
        not rules.is_file()
        or not Path("/usr/sbin/logrotate").exists()
        or not Path("/run/systemd/system").is_dir()
    ):
        return "not applicable"
    if (
        sha(rules) not in (DEFAULT, BOUNDED)
        or run("findmnt", "-n", "-T", "/var/log", "-o", "TARGET,FSTYPE").split()
        != ["/var/log", "tmpfs"]
        or shutil.disk_usage("/var/log").total > 128 * 1024**2
    ):
        return "keep custom log configuration"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if sha(rules) == DEFAULT:
            cfg = folder / "rsyslog"
            cfg.write_text(bounded_rules(rules.read_text()))
            if sha(cfg) != BOUNDED:
                raise ValueError("Unknown log rotation")
            run("sudo", "-n", "/usr/sbin/logrotate", "--debug", cfg)
            backup(rules, run)
            install(cfg, rules, run)
        for ext, content in [(".service", SERVICE), (".timer", TIMER)]:
            dest = Path("/etc/systemd/system") / (UNIT + ext)
            if dest.exists() and dest.read_text() != content:
                raise ValueError("Custom timer configuration " + str(dest))
            src = folder / dest.name
            src.write_text(content)
            install(src, dest, run)
        run("sudo", "-n", "systemctl", "daemon-reload")
        run("sudo", "-n", "systemctl", "enable", "--now", UNIT + ".timer")
        run("systemctl", "is-active", UNIT + ".timer")
    return "Check rsyslog every 5 minutes, rotate at 6 MiB or daily"
