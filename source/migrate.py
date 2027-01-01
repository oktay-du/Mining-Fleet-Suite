"""Local, offline adoption of existing files. Never run a miner or SSH client."""

import argparse
import json
import os
import re
import tempfile
from pathlib import Path

import fleet
import nodes
import releases


def publish(path: Path, content: str) -> None:
    """Publish complete private files without overwriting an existing registration."""
    releases.reject_links(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        draft = Path(tmp) / "draft"
        draft.write_bytes(content.encode("ascii"))
        draft.chmod(0o600)
        os.link(draft, path)


def miner(name: str, archive: Path, expected: str, apply: bool = False) -> str:
    """Require a separately authenticated publisher archive hash, not local metadata."""
    if name not in releases.CATALOG or name == "opacrad":
        raise ValueError("Expected a supported miner")
    if not re.fullmatch("[a-fA-F0-9]{64}", expected):
        raise ValueError("Provide the trusted release archive SHA-256")
    releases.reject_links(archive)
    if not archive.is_file() or not 0 < archive.stat().st_size <= releases.LIMIT:
        raise ValueError("Invalid archive")
    folder = fleet.HOME / "bin"
    exe = folder / releases.binary(name)
    record = releases.receipt(folder, name)
    releases.reject_links(exe)
    releases.reject_links(record)
    with fleet.lock("control"), fleet.lock("runner"):
        old = fleet.read("bin/versions.json", {}).get(name, {})
        if old.get("asset") != "sha256:" + expected.lower():
            raise ValueError("Wrong archive for installed release")
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            copy = Path(tmp) / "release"
            with archive.open("rb") as src, copy.open("xb") as dst:
                remaining = releases.LIMIT
                while chunk := src.read(1024**2):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError("Archive exceeds size limit")
                    dst.write(chunk)
            if releases.digest(copy) != expected.lower():
                raise ValueError("Archive checksum mismatch")
            reference = Path(tmp) / exe.name
            releases.unpack(copy, reference)
            digest = releases.digest(reference)
        if digest != old.get("sha256") or digest != releases.checked_file(exe):
            raise ValueError("Installed executable differs from the verified archive")
        if record.exists():
            if not releases.verified(folder, name, digest):
                raise ValueError("Conflicting receipt")
            return "Already verified"
        if apply:
            publish(record, digest)
            return "Receipt added"
        return "Verified, no receipt written"


def aliases(source: Path, names: list[str], apply: bool = False) -> str:
    """Import only explicit hosts from a restricted, self-contained config."""
    releases.reject_links(source)
    if not source.is_file() or not 0 < source.stat().st_size <= 65536:
        raise ValueError("Expected a small SSH config")
    if os.name == "posix" and (
        source.stat().st_uid != os.getuid() or source.stat().st_mode & 0o022
    ):
        raise PermissionError("Unsafe SSH config")
    hosts: dict[str, dict[str, str]] = {}
    current: dict[str, str] = {}
    for line in source.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, value = line.split()
        key = key.lower()
        if key == "host":
            if (
                not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,200}", value)
                or value.lower() in hosts
            ):
                raise ValueError("Expected one unique literal host per block")
            current = {}
            hosts[value.lower()] = current
            continue
        if not hosts or key in current:
            raise ValueError("Global or duplicate directive")
        if key in ("hostname", "user", "hostkeyalias"):
            valid = re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.:-]*", value) is not None
        elif key == "port":
            valid = value.isascii() and value.isdigit() and 1 <= int(value) <= 65535
        elif key == "identitiesonly":
            valid = value.lower() in ("yes", "no")
        elif key == "identityfile":
            valid = re.fullmatch(r"~/\.ssh/[A-Za-z0-9_][A-Za-z0-9_.-]*", value) is not None
        else:
            raise ValueError("Unsupported SSH directive")
        if not valid:
            raise ValueError("Unsupported SSH value")
        current[key] = value
    selected = list(dict.fromkeys(n.lower() for n in names))
    if not selected or any(not hosts.get(n, {}).get("hostname") for n in selected):
        raise ValueError("Each requested alias must have a HostName")
    output = "".join(
        "Host " + n + "\n" + "".join(f"    {k} {v}\n" for k, v in hosts[n].items())
        for n in selected
    )
    target = fleet.HOME / "ssh.conf"
    releases.reject_links(target)
    if target.exists():
        raise FileExistsError("Review existing ssh.conf manually")
    if apply:
        fleet.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        publish(target, output)
    return output


def node(expected: str, apply: bool = False) -> str:
    """Confirm a legacy node against an independent executable hash."""
    if not re.fullmatch("[a-fA-F0-9]{64}", expected):
        raise ValueError("Provide the trusted node executable SHA-256")
    record = fleet.HOME / "node-local.json"
    releases.reject_links(record)
    with fleet.lock("node-install"), fleet.lock("control"):
        cfg = fleet.read("node.json", {})
        path = Path(cfg.get("exe", ""))
        releases.reject_links(path)
        if path.name.lower() != nodes.EXE or not os.access(path, os.X_OK):
            raise ValueError("Expected an existing local node")
        digest = releases.checked_file(path)
        if digest != expected.lower() or cfg.get("sha256") != digest:
            raise ValueError("Legacy node hash mismatch. Register manually.")
        data = {"exe": str(path), "sha256": digest}
        if record.exists():
            if fleet.read("node-local.json", {}) != data:
                raise ValueError("Conflicting registration")
            return "Already verified"
        if apply:
            publish(record, json.dumps(data))
            return "Node registration confirmed"
        return "Verified, no registration written"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="action")
    binary = sub.add_parser("miner")
    binary.add_argument("name", choices=sorted(set(releases.CATALOG) - {"opacrad"}))
    binary.add_argument("archive", type=Path)
    binary.add_argument("sha256", help="Independently authenticated archive SHA-256")
    ssh = sub.add_parser("ssh")
    ssh.add_argument("names", nargs="+")
    ssh.add_argument("--source", type=Path, default=Path.home() / ".ssh/config")
    local = sub.add_parser("node")
    local.add_argument("sha256", help="Independently authenticated executable SHA-256")
    for command in (binary, ssh, local):
        command.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.action == "miner":
        print(miner(args.name, args.archive.absolute(), args.sha256, args.apply))
    elif args.action == "node":
        print(node(args.sha256, args.apply))
    else:
        print(aliases(args.source.absolute(), args.names, args.apply))
        print("Saved" if args.apply else "Preview only")


if __name__ == "__main__":
    main()
