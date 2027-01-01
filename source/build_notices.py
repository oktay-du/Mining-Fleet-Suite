"""Collect the notices from the actual local build environment. No downloads."""

import hashlib
import io
import json
import sys
import zipfile
from importlib.metadata import distribution
from pathlib import Path


def collect():
    pyinstaller = distribution("pyinstaller")
    if pyinstaller.version != "6.22.3" or sys.version_info[:3] != (3, 14, 11):
        raise ValueError("Require Python 3.14.11 and PyInstaller 6.22.3.")
    source = Path(sys.base_prefix)
    license_file = next(
        f for f in (pyinstaller.files or []) if str(f).endswith("/licenses/COPYING.txt")
    )
    sections = [
        (
            "CPython " + sys.version.split()[0] + " and bundled libraries",
            source / "LICENSE.txt",
        ),
        ("Tcl 9.0.5", Path(__file__).parent / "security/notices/tcl.txt"),
        ("Tk 9.0.5", Path(__file__).parent / "security/notices/tk.txt"),
        ("PyInstaller " + pyinstaller.version, Path(license_file.locate())),
    ]
    text = ["Runtime notices for the Windows build. See also THIRD_PARTY.md.\n"]
    for title, path in sections:
        data = path.read_text(encoding="utf-8-sig")
        if len(data) < 500 or "license" not in data.lower():
            raise ValueError("Incomplete runtime notice for " + title)
        text.append(f"\n\n=== {title} ===\n\n" + data)
    return "".join(text)


def verify_runtime(executable=None):
    """Check the bytes that will ship, including the copy inside the updater."""
    pins = json.loads(Path("security/runtime.json").read_text("utf8"))
    tls = "libssl-3.dll"
    if set(pins) != {"libcrypto-3.dll", tls, "zlib1.dll"}:
        raise ValueError("Incomplete runtime pins")

    def check(name, data):
        if hashlib.sha256(data).hexdigest() != pins[name]:
            raise ValueError("Unreviewed Windows runtime library " + name)

    if executable is None:
        for name in pins:
            check(name, (Path("dist/MiningFleet/_internal") / name).read_bytes())
        return
    from PyInstaller.archive.readers import CArchiveReader

    outer = CArchiveReader(str(executable))
    with zipfile.ZipFile(io.BytesIO(outer.extract("fleet-package.zip"))) as inner:
        for name in pins:
            check(name, inner.read("_internal/" + name))
            # Check each outer copy, including zlib when Tk is collected.
            if name != "zlib1.dll" or name in outer.toc:
                check(name, outer.extract(name))


def freeze(mode):
    """Generate the two reviewed specs from the installed PyInstaller templates."""
    import os

    from PyInstaller.__main__ import run
    from PyInstaller.building.makespec import main

    import devices
    import matrix_updater as up
    import suite_link

    if suite_link.VERSION != up.VERSION or mode not in ("desktop", "updater"):
        raise ValueError("Invalid target or version mismatch.")
    notices = collect()
    system = Path(os.environ["SYSTEMROOT"])
    python = Path(sys.base_prefix)
    os.environ["PATH"] = os.pathsep.join(
        map(str, (python, python / "DLLs", system / "System32", system))
    )
    one = mode == "updater"
    if one:
        name = suite_link.windows_release_name(up.VERSION)
        script = "matrix_updater.py"
        data = ["build/fleet-package.zip"]
        up.inspect(Path(data[0]))
    else:
        name = "MiningFleet"
        script = "desktop.py"
        data = ["build/RUNTIME-NOTICES.txt", script, "runtime314.py", *devices.PACKAGE]
        Path("build").mkdir(exist_ok=True)
        Path(data[0]).write_text(notices, encoding="utf8", newline="\n")
    spec = Path(
        main(
            [script],
            name=name,
            onefile=one,
            excludes=["pyexpat", "xml", "xmlrpc"],
            noupx=True,
            shorthand_manifest=None,
            datas=[(d, ".") for d in data],
        )
    )
    text = spec.read_text("utf8")
    marker = "pyz = PYZ(a.pure)"
    if text.count(marker) != 1:
        raise ValueError("Unexpected spec format.")
    # The Windows 10+ target supplies its own system API sets and UCRT.
    policy = """from pathlib import Path
import os
import sys
import hashlib
import json
pins = json.loads(Path("security/python314.json").read_bytes())
for rel, digest in pins.items():
    if hashlib.sha256((Path(sys.base_prefix)/rel).read_bytes()).hexdigest()!=digest:
        raise ValueError("Unpatched build input " + rel)
approved = []
for entry in a.binaries:
    name, origin, kind = entry
    path = Path(origin).resolve(strict=True)
    if "expat" in name.lower():
        raise ValueError("Unexpected XML runtime " + name)
    if path.parent == (Path(os.environ["SYSTEMROOT"]) / "System32").resolve() and path.name.lower() in ("api-ms-win-core-path-l1-1-0.dll","ucrtbase.dll"):
        continue
    if path.parent not in (Path(sys.base_prefix).resolve(), (Path(sys.base_prefix) / "DLLs").resolve()):
        raise ValueError("Unreviewed binary origin for " + name)
    approved.append(entry)
a.binaries = approved
"""
    if one:
        policy += """
class FleetEXE(EXE):
    def _bootloader_file(self, exe, extension=None):
        loader = Path("build/fleet-run.exe").resolve(strict=True)
        if hashlib.sha256(loader.read_bytes()).hexdigest() != Path("security/bootloader.sha256").read_text().strip():
            raise ValueError("Unreviewed updater bootloader")
        return str(loader)
EXE = FleetEXE
"""
    else:
        # Use the same audited Analysis and COLLECT for native dependencies.
        # CPython's isolated PyInstaller host ignores PYTHON_JIT. Our desktop
        # host loads only two local stdlib archives and the local app files.
        policy += """import zipfile
lib = (Path(sys.base_prefix) / 'Lib').resolve()
with zipfile.ZipFile('build/stdlib.zip', 'w', zipfile.ZIP_DEFLATED) as bundle:
    for module, origin, kind in sorted(a.pure):
        if not origin:
            continue
        src = Path(origin).resolve(strict=True)
        if src.is_relative_to(lib) and not src.is_relative_to(lib / 'site-packages'):
            bundle.write(src, src.relative_to(lib).as_posix())
        elif src.parent != Path.cwd() or src.name not in {d[0] for d in a.datas}:
            raise ValueError('Unreviewed Python module ' + module)
a.datas.append(('stdlib.zip', str(Path('build/stdlib.zip').resolve()), 'DATA'))
"""
        text += """
import shutil
from PyInstaller.utils.win32 import icon, winmanifest
dest = Path(DISTPATH) / 'MiningFleet' / 'MiningFleet.exe'
manifest = winmanifest.read_manifest_from_executable(str(dest))
shutil.copyfile('build/desktop-host.exe', dest)
icon.CopyIcons(str(dest), [str(Path(HOMEPATH) / 'PyInstaller/bootloader/images/icon-console.ico')])
winmanifest.write_manifest_to_executable(str(dest), manifest)
"""
    spec.write_text(text.replace(marker, policy + marker), encoding="utf8", newline="\n")
    run(["--noconfirm", "--clean", str(spec)])
    verify_runtime(Path("dist") / (name + ".exe") if one else None)
    if not one:
        up.check_layout(up.inventory(Path("dist/MiningFleet")))


if __name__ == "__main__":
    from runtime314 import require_target

    if sys.argv[1] in ("desktop", "updater"):
        require_target()
    freeze(sys.argv[1])
