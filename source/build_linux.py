"""Build a private Linux x64 directory in an empty output folder."""

import hashlib
import platform
import shutil
import sys
import tempfile
from importlib.metadata import distribution, version
from pathlib import Path


def verify_runtime(folder: Path) -> None:
    """Require the reviewed Python/OpenSSL, FreeType and Tcl/Tk builds."""
    pins = {
        "libpython3.13.so.1.0": "3430e48545ca9aa6762078b3030133b03b0f4d8a57876138ff7da497c3da777d",
        "libtcl9tk9.0.so": "7cba8481c7ed6d64468e9c74431620768b51863d19421435847c156f24190eba",
        "libtcl9.0.so": "f9be96f89b45edcd91d6f94bc417065234adc7f4073a82198bf6116d643c9ad0",
    }
    for name, expected in pins.items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
            raise ValueError(
                "Unexpected runtime library. See Review/OpenSSL.md and Review/Tk-Build.md for "
                + name
            )


def build(output):
    from PyInstaller.__main__ import run

    import devices

    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or sys.version_info[:3] != (3, 13, 18)
        or version("pyinstaller") != "6.22.3"
    ):
        raise RuntimeError("Expected Linux x64, CPython 3.13.18 and PyInstaller 6.22.3")
    verify_runtime(Path(sys.base_prefix) / "lib")
    if (output / "MiningFleet").exists():
        raise FileExistsError("Select an empty build destination")
    root = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as work:
        run(
            [
                "--noupx",
                "--onedir",
                "--name",
                "MiningFleet",
                "--specpath",
                work,
                "--workpath",
                work,
                "--distpath",
                str(output),
                f"--add-data={root / 'fonts.conf'}:.",
                *[f"--add-data={root / f}:." for f in devices.PACKAGE],
                str(root / "desktop.py"),
            ]
        )
    verify_runtime(output / "MiningFleet" / "_internal")
    notices = output / "MiningFleet" / "Notices"
    notices.mkdir()
    shutil.copy(Path(sys.base_prefix) / "lib/python3.13/LICENSE.txt", notices / "Python.txt")
    license_file = next(
        f
        for f in (distribution("pyinstaller").files or ())
        if str(f).endswith("/licenses/COPYING.txt")
    )
    shutil.copy(license_file.locate(), notices / "PyInstaller.txt")


if __name__ == "__main__":
    build(Path(sys.argv[1]).absolute())
