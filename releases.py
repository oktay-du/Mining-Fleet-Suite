"""Fetch a single named executable from a stable release. Never run installers."""

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import struct
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

WIN = os.name == "nt"
CATALOG = {
    "opacrad": (
        "opacra/opacra",
        "opacrad",
        r"opacra-v[\d.]+-win-x64\.zip",
        r"opacra-v[\d.]+-linux-x64\.tar\.gz",
    ),
    "opca": (
        "opacra/opacra-xmrig",
        "opacra-xmrig",
        r"opacra-xmrig-[\d.]+-opacra-[\d.]+-win-x64\.zip",
        r"opacra-xmrig-[\d.]+-opacra-[\d.]+-linux-x64\.tar\.gz",
    ),
    "xmrig": (
        "xmrig/xmrig",
        "xmrig",
        r"xmrig-[\d.]+-windows-x64\.zip",
        r"xmrig-[\d.]+-linux-static-x64\.tar\.gz",
    ),
    "srb": (
        "doktor83/SRBMiner-Multi",
        "SRBMiner-MULTI",
        r"SRBMiner-Multi-[\d-]+-win64\.zip",
        r"SRBMiner-Multi-[\d-]+-Linux\.tar\.gz",
    ),
    "onezero": (
        "OneZeroMiner/onezerominer",
        "onezerominer",
        r"onezerominer-win64-[\d.]+\.zip",
        r"onezerominer-linux-[\d.]+\.tar\.gz",
    ),
    "lol": (
        "Lolliedieb/lolMiner-releases",
        "lolMiner",
        r"lolMiner_v[\da-z.]+_Win64\.zip",
        r"lolMiner_v[\da-z.]+_Lin64\.tar\.gz",
    ),
}
LIMIT = 256 * 1024**2


def reject_links(path):
    if os.name == "nt" and (
        str(path).startswith("\\\\")
        or any(":" in part or part.endswith((" ", ".")) for part in path.parts[1:])
    ):
        raise ValueError("Local path without alternate streams required")
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected an absolute local path")
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError("Redirected application path")


def trusted_root(path):
    resolved = path.resolve(strict=True)
    for part in (resolved, *resolved.parents):
        info = part.stat()
        if info.st_uid or info.st_mode & 0o022:
            raise PermissionError("Unsafe system executable or parent")
    if not resolved.is_file():
        raise ValueError("Expected a regular file")


def clean_environment():
    """Do not pass loader overrides, Python hooks or service redirections to tools."""
    keep = {
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "LC_ALL",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "TEMP",
        "TMP",
        "TMPDIR",
        "SYSTEMROOT",
        "WINDIR",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "SSH_AUTH_SOCK",
        "DISPLAY",
        "XAUTHORITY",
        "XDG_RUNTIME_DIR",
        "WAYLAND_DISPLAY",
        "CUDA_VISIBLE_DEVICES",
        "ROCR_VISIBLE_DEVICES",
        "GPU_DEVICE_ORDINAL",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    if os.name == "nt":
        system = Path(system_tool("tasklist.exe")).parent
        env.update(PATH=str(system), SYSTEMROOT=str(system.parent), WINDIR=str(system.parent))
    else:
        env["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    return env


def checked_file(path):
    reject_links(path)
    if not path.is_file():
        raise ValueError("Missing regular file")
    if os.name == "posix":
        for entry in (path, path.parent):
            info = entry.stat()
            if info.st_uid not in (0, os.getuid()) or info.st_mode & 0o022:
                raise PermissionError("Unsafe ownership or permissions")
    return digest(path)


def receipt(folder, name):
    return folder.parent / ("verified-" + binary(name) + ".sha256")


def verified(folder, name, expected):
    # An editable versions.json alone must never authorize new executable bytes.
    record = receipt(folder, name)
    path = folder / binary(name)
    reject_links(record)
    reject_links(path)
    if not record.is_file() or not path.is_file():
        return False
    checked_file(record)
    return record.stat().st_size == 64 and expected == record.read_text(
        "ascii"
    ) == checked_file(path)


def system_tool(name):
    """Resolve only operating system tools, never from the application directory or PATH."""
    if os.name == "nt":
        import ctypes

        approved = {
            "nvidia-smi": "nvidia-smi.exe",
            "arp.exe": "arp.exe",
            "tasklist.exe": "tasklist.exe",
            "netstat.exe": "netstat.exe",
            "ssh": "OpenSSH/ssh.exe",
            "scp": "OpenSSH/scp.exe",
        }
        if name not in approved:
            raise ValueError("Unsupported system tool.")
        buf = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
        if not 0 < length < len(buf):
            raise OSError("Cannot locate system tools.")
        candidate = Path(buf.value) / approved[name]
        if name == "nvidia-smi" and not candidate.is_file():
            folder = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 38, None, 0, folder) != 0:
                raise FileNotFoundError("Program Files unavailable")
            candidate = Path(folder.value) / "NVIDIA Corporation/NVSMI/nvidia-smi.exe"
        if not candidate.is_file():
            raise FileNotFoundError("Missing system tool: " + name)
        reject_links(candidate)
        return str(candidate)
    if name not in {
        "git",
        "nice",
        "make",
        "rustup",
        "modinfo",
        "lspci",
        "nvidia-smi",
        "findmnt",
        "python3",
        "install",
        "mv",
        "true",
        "logrotate",
        "shutdown",
        "unlink",
        "ip",
        "ssh",
        "scp",
        "systemctl",
        "sudo",
        "ss",
        "patch",
    }:
        raise ValueError("Unsupported system tool.")
    for root in ("/usr/bin", "/usr/sbin", "/bin", "/sbin"):
        candidate = Path(root) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            trusted_root(candidate)
            return str(candidate)
    raise FileNotFoundError("Missing system tool: " + name)


def binary(name):
    return CATALOG[name][1] + (".exe" if WIN else "")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_source(url):
    if any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in url):
        raise ValueError("Invalid URL characters")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.netloc.lower() not in {
        "codeload.github.com",
        "api.github.com",
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
    }:
        raise ValueError("Unexpected release host.")


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_source(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, *, timeout=35):
    check_source(url)
    opener = urllib.request.build_opener(ReleaseRedirect())
    return opener.open(
        urllib.request.Request(url, headers={"User-Agent": "Mining-Fleet-Suite"}),
        timeout=timeout,
    )


def latest(name):
    if platform.machine().lower() not in (
        "amd64",
        "x86_64",
    ) or platform.system() not in ("Linux", "Windows"):
        raise ValueError("Only Windows and Linux x64 are supported.")
    repo, _, win, linux = CATALOG[name]
    with fetch("https://api.github.com/repos/" + repo + "/releases/latest") as r:
        release = json.loads(r.read(2_000_000))
    if release["draft"] or release["prerelease"]:
        raise ValueError("Stable release required")
    (asset,) = [
        a
        for a in release["assets"]
        if re.fullmatch(win if WIN else linux, a["name"], re.IGNORECASE)
    ]
    url = asset["browser_download_url"]
    tag = release["tag_name"]
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}", tag)
        or url != f"https://github.com/{repo}/releases/download/{tag}/{asset['name']}"
    ):
        raise ValueError("Unexpected download URL")
    if (
        not re.fullmatch("sha256:[0-9a-f]{64}", asset.get("digest") or "")
        or not 0 < asset["size"] <= LIMIT
    ):
        raise ValueError("Missing SHA-256 or invalid asset size")
    return release["tag_name"], asset


def unpack(archive, target):
    member_name = binary("xmrig") if target.name == binary("opca") else target.name
    iszip = zipfile.is_zipfile(archive)
    with zipfile.ZipFile(archive) if iszip else tarfile.open(archive, "r:gz") as bundle:
        if isinstance(bundle, zipfile.ZipFile):
            if len(bundle.infolist()) > 20000:
                raise ValueError("Too many archive entries")
            (zinfo,) = [
                m
                for m in bundle.infolist()
                if not m.is_dir() and Path(m.filename).name == member_name
            ]
            if stat.S_ISLNK(zinfo.external_attr >> 16):
                raise ValueError("Linked archive entry")
            name, size, stream = zinfo.filename, zinfo.file_size, bundle.open(zinfo)
        else:
            selected = []
            for index, entry in enumerate(bundle):
                if index >= 20000 or entry.offset_data + entry.size > 4 * LIMIT:
                    raise ValueError("Archive exceeds extraction budget")
                if entry.isfile() and Path(entry.name).name == member_name:
                    selected.append(entry)
            (tinfo,) = selected
            name, size, stream = tinfo.name, tinfo.size, bundle.extractfile(tinfo)
            if stream is None:
                raise ValueError("Unreadable member")
        with stream:
            if name.startswith("/") or ":" in name or "\\" in name or ".." in name.split("/"):
                raise ValueError("Unsafe archive entry")
            if not 0 < size <= LIMIT:
                raise ValueError("Unexpected executable size")
            with target.open("xb") as out:
                shutil.copyfileobj(stream, out)
                if out.tell() != size:
                    raise ValueError("Truncated archive entry")
        with target.open("rb") as f:
            header = f.read(64)
            valid = len(header) == 64
            if WIN and valid and header[:2] == b"MZ":
                offset = struct.unpack_from("<I", header, 60)[0]
                f.seek(offset)
                signature = f.read(26)
                valid = (
                    offset >= 64
                    and signature[:6] == b"PE\0\0\x64\x86"
                    and signature[24:] == b"\x0b\x02"
                )
            else:
                valid = (
                    not WIN
                    and valid
                    and header[:6] == b"\x7fELF\x02\x01"
                    and header[18:20] == b"\x3e\x00"
                )
            if not valid:
                raise ValueError("Wrong binary format or architecture")
        target.chmod(0o700)


def refresh(folder, names, apply=False):
    reject_links(folder / "versions.json")
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    manifest = folder / "versions.json"
    versions = json.loads(manifest.read_text()) if manifest.exists() else {}
    result, changes = {}, []
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        for name in names:
            tag, asset = latest(name)
            final = folder / binary(name)
            reject_links(final)
            old = versions.get(name, {})
            current = (
                final.is_file()
                and old.get("asset") == asset["digest"]
                and verified(folder, name, old.get("sha256"))
            )
            result[name] = f"{tag} " + ("current" if current else "available")
            if current or not apply:
                continue
            if shutil.disk_usage(folder).free < LIMIT + asset["size"]:
                raise OSError("Not enough disk space")
            archive = stage / asset["name"]
            with fetch(asset["browser_download_url"]) as r, archive.open("xb") as f:
                remaining = asset["size"]
                while chunk := r.read(1024**2):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError("Download exceeds expected size")
                    f.write(chunk)
            if remaining or "sha256:" + digest(archive) != asset["digest"]:
                raise ValueError("Archive verification failed")
            src = stage / final.name
            unpack(archive, src)
            versions[name] = {
                "tag": tag,
                "asset": asset["digest"],
                "sha256": digest(src),
            }
            record = receipt(folder, name)
            reject_links(record)
            proof = stage / record.name
            proof.write_text(versions[name]["sha256"], encoding="ascii")
            proof.chmod(0o600)
            changes.extend([(src, final), (proof, record)])
            result[name] = f"{tag} installed"
        if changes:
            temp = stage / manifest.name
            temp.write_text(json.dumps(versions, indent=2))
            backups = []
            try:
                for src, dest in changes + [(temp, manifest)]:
                    backup = stage / (dest.name + ".old")
                    if dest.exists():
                        shutil.copy2(dest, backup)
                    src.replace(dest)
                    backups.append((dest, backup))
            except Exception:
                for dest, backup in reversed(backups):
                    if backup.exists():
                        backup.replace(dest)
                    else:
                        dest.unlink(missing_ok=True)
                raise
    return result
