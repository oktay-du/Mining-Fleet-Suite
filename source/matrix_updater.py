"""Offline updater for dedicated MiningFleet directories. Never starts the app."""

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from io import TextIOWrapper
from pathlib import Path

import fleet_discovery as discovery

PRODUCT = "mining-fleet"
NAME = "MiningFleet"
EXE = NAME + ".exe"
MARK = ".mining-fleet.json"
VERSION = "0.1.5"
TOOL = "0.1.1"
DATA = Path(__file__).parent / "fleet-package.zip"
PROFILE = Path.home() / ".mining-suite"
DEFAULT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / NAME


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def linked(p):
    return p.is_symlink() or (
        p.exists() and bool(getattr(p.stat(), "st_file_attributes", 0) & 1024)
    )


def checkpath(p):
    require(
        p.is_absolute()
        and ".." not in p.parts
        and not str(p).startswith("\\\\")
        and bool(p.name)
        and not p.name.lower().endswith(discovery.BACKUPS)
        and not (
            p.parent == Path(p.anchor)
            and p.name.lower() in {"windows", "users", "program files", "program files (x86)"}
        )
        and (
            p.name == NAME
            or ((p / EXE).is_file() and ((p / MARK).is_file() or (p / "_internal").is_dir()))
        ),
        "Bitte einen lokalen Programmordner oder ein neues Ziel namens MiningFleet waehlen.",
    )
    require(
        not p.is_relative_to(PROFILE) and not PROFILE.is_relative_to(p),
        "Der Programmordner muss ausserhalb des Benutzerprofils .mining-suite liegen.",
    )
    require(
        not any(linked(i) for i in (p, *p.parents)),
        "Redirected folder left unchanged.",
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(p):
    out = {}
    for parent, dirs, files in os.walk(p, onerror=lambda e: fail(str(e))):
        for name in dirs + files:
            item = Path(parent) / name
            require(not linked(item), "Link in application directory.")
            if name in files and item != p / MARK:
                out[item.relative_to(p).as_posix()] = digest(item.read_bytes())
    return out


def fail(msg):
    raise ValueError(msg)


# Reviewed Windows x64 layout with Python 3.14.11 and PyInstaller 6.22.3.
# Review each path change independently before changing this pin. This binds
# the complete set of names, not the origin or signature of the binaries.
PREVIOUS_LAYOUT = "a49ac59be772ea038cfdc60b4a219168dbb6cfa1b53bf4abb9c896d2d094e743"
R3_LAYOUT = "39f2de32099fa1e855913b18246d19ca445482672b747d1e775cd880d8e1cee4"


LEGACY_313 = "50beb451f8bd19d3015304c394d9899cb1b165edecdca59fbd9c24e333529b86"
LEGACY_314 = "1fe850e4fffdc3e934f79a2a51eef37d34408f47ee6888051a43cbe887ad06d6"
LAYOUT = "294f2aa35a888852d02c1c2d4b4a5463ff97cccfdfb175c9b6b1fd16dd33367e"
# All 984 paths and file digests from the original portable R3 desktop.
PORTABLE_R3 = "738d9f0e5317533828b24e3a29fd449c609b8233ee556c78d5d4dc4760c3613e"


# Complete inventories from the two previous private Windows distributions.
PORTABLE_WINDOWS = {
    "532edb60669e17c92b06781f12bde3711bf3b6b2b930aa3120525e2e376cfb7f",
    "2ce9004ce957321a7892687c4789916fdb21b18350b591b026f9c8fb937e00bf",
    "671dc0b7a99cf796461bedff4e48dd6411f74e785afc55210faef70e4727540d",
    "8d9a08e621e1fc4730a8d510d8783bf4f54c8e3d1ea55658d692904851c5d4d5",
}


def layout_hash(names):
    return digest(json.dumps(sorted(names)).encode("ascii"))


def check_layout(names):
    require(layout_hash(names) == LAYOUT, "Unreviewed package layout.")


def pack(src, dest):
    files = inventory(src)
    require(EXE in files, "Full package missing.")
    check_layout(files)
    check_executable((src / EXE).read_bytes())
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            z.write(src / name, name)
        z.writestr(
            MARK,
            json.dumps({"app": PRODUCT, "version": VERSION, "files": files}, sort_keys=True),
        )


def check_executable(buf):
    require(len(buf) >= 64 and buf[:2] == b"MZ", "Windows executable required.")
    offset = struct.unpack_from("<I", buf, 60)[0]
    require(
        64 <= offset <= len(buf) - 26
        and buf[offset : offset + 6] == b"PE\0\0\x64\x86"
        and buf[offset + 24 : offset + 26] == b"\x0b\x02",
        "Windows x64 package required.",
    )


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def manifest(data):
    m = json.loads(data)
    require(
        isinstance(m, dict)
        and m.get("app") == PRODUCT
        and isinstance(m.get("files"), dict)
        and EXE in m["files"]
        and all(
            isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v) for v in m["files"].values()
        )
        and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(m.get("version", ""))),
        "Invalid application identifier.",
    )
    return m


def snapshot_install(p):
    marker = p / MARK
    require(p.is_dir() and not linked(p) and not linked(marker), "Invalid installation path.")
    files = inventory(p)
    if not marker.exists():
        # The unmarked portable variant can only match the entire checked
        # payload. Never grant write access from a directory listing alone.
        if layout_hash(files) == LAYOUT and DATA.is_file():
            inspect(DATA)
            with zipfile.ZipFile(DATA) as bundle:
                original = manifest(bundle.read(MARK))
            require(files == original["files"], "Modified portable installation.")
            return original["version"], files
        require(
            digest(json.dumps(files, sort_keys=True).encode())
            in PORTABLE_WINDOWS | {PORTABLE_R3},
            "Unbekannter Ordner. Bitte die bestehende MiningFleet-Installation auswaehlen.",
        )
        return "0.1.2", files
    require(marker.is_file(), "Invalid installation manifest.")
    m = manifest(marker.read_bytes())
    require(
        files == m["files"],
        "Local changes or extra files detected. Choose another folder.",
    )
    require(
        layout_hash(files) in {LAYOUT, LEGACY_314, LEGACY_313, R3_LAYOUT, PREVIOUS_LAYOUT},
        "Unknown installation layout.",
    )
    check_executable((p / EXE).read_bytes())
    return m["version"], files


def installed(p):
    return snapshot_install(p)[0]


def inspect(package, stage=None):
    require(package.is_file(), "Offline package missing.")
    with zipfile.ZipFile(package) as z:
        require(MARK in z.namelist(), "Manifest missing.")
        require(sum(i.file_size for i in z.infolist()) <= 512 * 1024**2, "Package too large.")
        m = manifest(z.read(MARK))
        check_layout(m["files"])
        names = set(m["files"]) | {MARK}
        require(
            m["version"] == VERSION
            and set(z.namelist()) == names
            and len(names) == len(z.namelist()) == len({s.lower() for s in names}),
            "Incomplete or ambiguous package.",
        )
        for name in names:
            require(
                not any(
                    s in (".", "..", "")
                    or s.endswith((" ", "."))
                    or re.fullmatch(
                        r"(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])", s.split(".")[0].strip()
                    )
                    or re.search(r'[\x00-\x1f<>"/|?*]', s)
                    for s in name.split("/")
                )
                and not re.search(r"[:\\]", name),
                "Invalid file path.",
            )
            buf = z.read(name)
            if name == EXE:
                check_executable(buf)
            if name != MARK:
                require(digest(buf) == m["files"][name], "File verification failed.")
            if stage:
                dst = stage / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                with dst.open("xb") as stream:
                    stream.write(buf)
        return len(names) - 1


def previous(p):
    legacy = p.with_name(p.name + ".vorher")  # Older installations used a localized suffix.
    current = p.with_name(p.name + ".previous")
    return legacy if legacy.exists() and not current.exists() else current


def preview(root, back, package):
    checkpath(root)
    old, current = snapshot_install(root) if root.exists() else (None, None)
    prev = previous(root)
    require(not linked(prev), "Invalid rollback path.")
    last, prior = snapshot_install(prev) if prev.exists() else (None, None)
    if back:
        require(last and old, "No complete rollback available.")
        require(
            layout_hash(prior) in {LAYOUT, LEGACY_314, LEGACY_313, R3_LAYOUT, PREVIOUS_LAYOUT},
            "Unreviewed rollback layout.",
        )
        return ("Rollback", old, last), current, prior, prev
    inspect(package)
    require(old or not last, "Orphaned backup at destination. Choose another folder.")
    require(
        not old or tuple(map(int, old.split("."))) <= tuple(map(int, VERSION.split("."))),
        "Installed version is newer.",
    )
    return (("Update" if old else "New installation"), old, VERSION), current, prior, prev


def plan(root, back=False, package=DATA):
    return preview(root, back, package)[0]


def change(root, back=False, package=DATA, ask=input):
    approved = None if back else fingerprint(package)
    state = preview(root, back, package)
    (action, old, new), current, _, prev = state
    print(
        action,
        old or "-",
        "->",
        new,
        "\nZiel",
        root,
        "\nEinstellungen bleiben erhalten in",
        PROFILE,
        "\nMining Fleet und laufende Miner vor dem Wechsel schliessen.",
        "\nBei gleicher Version werden auch geaenderte Programmdateien erkannt.",
    )
    word = "ROLLBACK" if back else "UPDATE"
    if ask(word + " eingeben zum Bestaetigen, sonst Enter zum Abbrechen > ").strip() != word:
        print("Abgebrochen.")
        return False
    require(preview(root, back, package) == state, "Destination or backup changed.")
    if not back:
        require(fingerprint(package) == approved, "Package changed after preview.")
    root.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".fleet-", dir=root.parent))
    stage = work / "stage"
    saved = work / "saved"
    try:
        if not back:
            snapshot = work / "payload.zip"
            shutil.copyfile(package, snapshot)
            require(fingerprint(snapshot) == approved, "Package changed during staging.")
            inspect(snapshot, stage)
            staged_version, staged_files = snapshot_install(stage)
            require(staged_version == new, "Package verification failed.")
            if old == new and staged_files == current:
                print("Bereits aktuell. Sicherung bleibt erhalten.")
                shutil.rmtree(work)
                return False
        if prev.exists():
            prev.rename(saved)
        try:
            if old:
                root.rename(prev)
            try:
                (saved if back else stage).rename(root)
            except OSError:
                if old:
                    prev.rename(root)
                raise
        except OSError:
            if saved.exists() and not prev.exists():
                saved.rename(prev)
            raise
    except BaseException:
        if saved.exists():
            print("Rollback copy saved in", saved)
        else:
            shutil.rmtree(work)
        raise
    shutil.rmtree(work)
    print("Fertig. Die Anwendung wurde nicht gestartet.")
    return True


def shortcut_env(system, root, key):
    checkpath(root)
    require(key in ("DesktopDirectory", "Programs"), "Unexpected shortcut destination")
    require((root / EXE).is_file() and not linked(root / EXE), "Invalid shortcut target")
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "TEMP",
            "TMP",
            "PROGRAMFILES",
            "PROGRAMDATA",
        }
    }
    return dict(
        env,
        PATH=str(system),
        SYSTEMROOT=str(system.parent),
        WINDIR=str(system.parent),
        PSModulePath=str(system / "WindowsPowerShell/v1.0/Modules"),
        FLEET_EXE=str(root / EXE),
        FLEET_PLACE=key,
    )


def shortcuts(root):
    if os.name != "nt":
        return
    for key, title in [("DesktopDirectory", "Desktop"), ("Programs", "Start menu")]:
        if input("Verknuepfung anlegen fuer " + title + "? [j/N] ").strip().lower() not in (
            "y",
            "j",
        ):
            continue
        script = """$ErrorActionPreference='Stop'
$dest=Join-Path ([Environment]::GetFolderPath($env:FLEET_PLACE)) 'Mining Fleet.lnk'
if(Test-Path -LiteralPath $dest){Write-Output 'Existing shortcut kept.';exit 0}
$s=(New-Object -ComObject WScript.Shell).CreateShortcut($dest)
$s.TargetPath=$env:FLEET_EXE
$s.WorkingDirectory=Split-Path -LiteralPath $env:FLEET_EXE
$s.Save()"""
        import ctypes

        buf = ctypes.create_unicode_buffer(32768)
        require(
            0 < ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf)) < len(buf),
            "System directory unavailable",
        )
        ps = Path(buf.value) / "WindowsPowerShell/v1.0/powershell.exe"
        require(
            ps.is_file() and not any(linked(p) for p in (ps, *ps.parents)), "Missing PowerShell"
        )
        subprocess.run(
            [str(ps), "-NoProfile", "-NonInteractive", "-Command", script],
            env=shortcut_env(Path(buf.value), root, key),
            cwd=ps.parent,
            timeout=30,
            stdin=subprocess.DEVNULL,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


def select(path):
    p = Path(path.strip().strip('"'))
    require(p.is_absolute(), "Specify an absolute directory.")
    require(not str(p).startswith("\\\\"), "Bitte einen lokalen Pfad waehlen.")
    return p if p.name == NAME or (p / EXE).is_file() else p / NAME


def locate(deep=False):
    print("Suche lokale Mining-Fleet-Installationen ...", flush=True)
    home = PROFILE.parent
    folder = Path(sys.executable).parent
    drives = discovery.volumes()
    roots = [
        DEFAULT,
        folder,
        folder / NAME,
        DEFAULT.parent,
        home / "Desktop",
        home / "Downloads",
        home / "Documents",
        home,
        *drives,
    ]
    if os.name == "nt":
        roots = [p for p in roots if Path(p.anchor) in drives]
    hits, limited = discovery.search(
        roots, PROFILE, limit=150000 if deep else 18000, seconds=45 if deep else 6
    )
    if limited:
        print("Suchlimit erreicht. Mit 8 weiter suchen oder mit 3 den Ordner waehlen.")
    if len(hits) == 1:
        print("Installation automatisch gefunden. Vor dem Update wird der Inhalt geprueft.")
        return hits[0], hits
    if hits:
        print(
            "Mehrere Installationen gefunden. Bitte die Nummer der gewuenschten Installation waehlen."
        )
        return None, hits
    print(
        "Keine Installation gefunden. Mit 8 gruendlicher suchen oder mit 3 den Ordner waehlen."
    )
    if PROFILE.exists():
        print("Benutzerprofil vorhanden. Fuer eine neue Installation zuerst 2 waehlen.")
        return None, hits
    return DEFAULT, hits


def menu(root, found=None):
    if found is None:
        found = [
            p
            for p in dict.fromkeys((DEFAULT, root))
            if (p / MARK).is_file() or (p / EXE).is_file()
        ]
    while True:
        try:
            print("\nMINING FLEET", VERSION, "  /  MATRIX UPDATER", TOOL)
            print("Ziel", root or "noch nicht ausgewaehlt")
            print("Profil", PROFILE, "(wird unveraendert weiterverwendet)")
            if root is not None:
                print("Vorhandener Ordner wird geprueft." if root.exists() else "Neues Ziel.")
            print(
                "1  Installation oder Update pruefen und bestaetigen\n"
                "2  Standardordner\n3  Bestehenden Ordner auswaehlen\n4  Pfad eingeben\n"
                "5  Nur Neuinstallation\n6  Separates Ziel (Separate destination)\n"
                "7  Vorherige Installation wiederherstellen (Rollback)\n8  Erweiterte Suche auf lokalen Festplatten\n0  Beenden"
            )
            for i, p in enumerate(found, 10):
                print(i, p, "(Standardordner)" if p == DEFAULT else "")
            c = input("> ").strip()
            if c == "0":
                return
            if c == "2":
                root = DEFAULT
            elif c == "3":
                import tkinter as tk
                from tkinter import filedialog

                w = tk.Tk()
                w.withdraw()
                try:
                    path = filedialog.askdirectory(parent=w)
                finally:
                    w.destroy()
                if path:
                    root = select(path)
            elif c in ("4", "6"):
                target = select(input("Folder > "))
                require(c != "6" or not target.exists(), "Separate destination must be new.")
                root = target
            elif c == "8":
                root, found = locate(True)
            elif c in ("1", "5", "7"):
                if root is None:
                    print(
                        "Bitte zuerst die Nummer eines Treffers oder 3 fuer die Ordnerwahl eingeben."
                    )
                    continue
                require(
                    root not in found or root.is_dir(),
                    "Gefundener Ordner fehlt. Bitte erneut suchen.",
                )
                require(c != "5" or not root.exists(), "Folder already exists.")
                if change(root, c == "7") and c != "7":
                    if root not in found:
                        found.append(root)
                    shortcuts(root)
            elif c.isdigit() and 10 <= int(c) < 10 + len(found):
                root = found[int(c) - 10]
        except (
            ValueError,
            OSError,
            zipfile.BadZipFile,
            KeyError,
            subprocess.SubprocessError,
        ) as e:
            print("Hinweis", e)


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--runtime-info"]:
        from runtime314 import report

        report()
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path)
    g = parser.add_mutually_exclusive_group()
    for flag in ["version", "self-test", "check", "rollback"]:
        g.add_argument("--" + flag, action="store_true")
    a = parser.parse_args()
    if a.version:
        print(PRODUCT, VERSION, "Matrix Updater", TOOL)
    elif a.self_test:
        print("Package OK", inspect(DATA), "Files")
    else:
        root, found = (a.root, None) if a.root else locate()
        if a.check or a.rollback:
            require(root is not None, "Bitte Ziel mit --root angeben.")
            if a.check:
                print(*plan(root))
            else:
                change(root, True)
        else:
            menu(root, found)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        zipfile.BadZipFile,
        KeyError,
        EOFError,
        KeyboardInterrupt,
    ) as e:
        print("Cancel", e)
        sys.exit(1)
