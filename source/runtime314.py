"""Read-only runtime checks. No profile, network, devices or plugin activation."""

import json
import struct
import sys
from pathlib import Path


def state():
    jit = getattr(sys, "_jit", None)
    gil = getattr(sys, "_is_gil_enabled", None)
    return {
        "version": ".".join(map(str, sys.version_info[:3])),
        "implementation": sys.implementation.name,
        "bits": 8 * struct.calcsize("P"),
        "abi": sys.implementation.cache_tag,
        "gil": gil() if gil else None,
        "jitAvailable": bool(jit and jit.is_available()),
        "jitEnabled": bool(jit and jit.is_enabled()),
        "ignoreEnvironment": bool(sys.flags.ignore_environment),
        "safePath": sys.flags.safe_path,
        "siteDisabled": bool(sys.flags.no_site and sys.flags.no_user_site),
    }


def require_target(*, strict_jit=True):
    import sysconfig

    actual = state()
    if (
        actual["version"] != "3.14.11"
        or actual["implementation"] != "cpython"
        or actual["bits"] != 64
        or sysconfig.get_platform() != "win-amd64"
        or sysconfig.get_config_var("Py_GIL_DISABLED")
        or not actual["gil"]
        or (strict_jit and not (actual["jitAvailable"] and actual["jitEnabled"]))
    ):
        raise ValueError("Expected regular win_amd64 CPython 3.14.11 with GIL and JIT enabled")
    return actual


def desktop_libraries():
    if sys.platform != "win32":
        raise OSError("Windows desktop runtime required")
    import ctypes
    import hashlib
    import tkinter

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleHandleW.restype = ctypes.c_void_p
    root = Path(__file__).resolve().parent
    interp = tkinter.Tcl()
    result = {}
    origin = "bundled"
    python_dll = ""
    for name in (
        "python314.dll",
        "libcrypto-3.dll",
        "libssl-3.dll",
        "tcl90.dll",
        "tcl9tk90.dll",
        "zlib1.dll",
        "libtommath.dll",
    ):
        handle = (
            getattr(sys, "dllhandle", None)
            if name == "python314.dll"
            else kernel.GetModuleHandleW(name)
        )
        buf = ctypes.create_unicode_buffer(32768)
        if not handle or not 0 < kernel.GetModuleFileNameW(
            ctypes.c_void_p(handle), buf, len(buf)
        ) < len(buf):
            raise RuntimeError("Missing DLL " + name)
        file = Path(buf.value).resolve(strict=True)
        if name == "python314.dll":
            python_dll = str(file)
        if file.parent != root:
            if name != "python314.dll" or file.name.lower() != name:
                raise RuntimeError("Unexpected origin for " + name)
            origin = "registered"
        result[name] = hashlib.sha256(file.read_bytes()).hexdigest()
    return {
        "pythonDllPath": python_dll,
        "pythonOrigin": origin,
        "tcl": interp.eval("info patchlevel"),
        "loaded": result,
    }


APPROVAL_KEY = r"SOFTWARE\App-Verbund\SharedSetup\v3"
DLL_PIN = "b197419fe856549a3615d2040de386aca089b8c4a76905079dd2fed2bad528b4"


def machine_value():
    if sys.platform != "win32":
        raise NotImplementedError
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        APPROVAL_KEY,
        0,
        winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY,
    ) as key:
        raw, kind = winreg.QueryValueEx(key, "PythonApproval")
    if kind != winreg.REG_SZ or not isinstance(raw, str) or len(raw) > 16384:
        raise ValueError
    return raw


def unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def base_profile(raw):
    import re
    from pathlib import PureWindowsPath

    doc = json.loads(raw, object_pairs_hook=unique_fields)
    fixed = {"schema": 3, "python": "3.14.11", "gil": True, "jit": True}
    profiles = {
        "base": {"dll_sha256": DLL_PIN},
        "ai": {"torch": "2.17.0.dev20261228+cu135", "cuda": "13.5"},
        "training": {
            "torch": "2.14.1+cu132",
            "cuda": "13.2",
            "unsloth": "2026.12.17",
            "unsloth_zoo": "2026.12.14",
        },
    }
    if not isinstance(doc, dict) or set(doc) != set(fixed) | set(profiles):
        raise ValueError
    for key, value in fixed.items():
        if type(doc[key]) is not type(value) or doc[key] != value:
            raise ValueError
    for role, versions in profiles.items():
        obj = doc[role]
        hashes = {"sha256"} if role == "base" else {"sha256", "cfg_sha256"}
        if not isinstance(obj, dict) or set(obj) != set(versions) | hashes | {"exe"}:
            raise ValueError
        if any(obj[key] != value for key, value in versions.items()):
            raise ValueError
        if any(
            not isinstance(obj[key], str) or not re.fullmatch("[0-9a-f]{64}", obj[key])
            for key in hashes
        ):
            raise ValueError
        exe = obj["exe"]
        if not isinstance(exe, str) or not re.fullmatch(
            r'[A-Za-z]:\\[^/:*?"<>|\x00-\x1f]+', exe
        ):
            raise ValueError
        path = PureWindowsPath(exe)
        if (
            path.name.lower() != "python.exe"
            or str(path) != exe
            or any(x.endswith((" ", ".")) for x in path.parts)
        ):
            raise ValueError
    return doc["base"]


def check_base(profile):
    import ctypes
    import hashlib
    import os

    exe = Path(profile["exe"])
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    if kernel.GetDriveTypeW(exe.anchor) != 3 or exe.parent.name.lower() == "scripts":
        raise ValueError
    for parent in exe.parents:
        if parent.lstat().st_file_attributes & 1024:
            raise ValueError
    for parent in (exe.parent, exe.parent.parent):
        try:
            (parent / "pyvenv.cfg").lstat()
        except FileNotFoundError:
            continue
        raise ValueError
    dll = exe.with_name("python314.dll")
    for path, key in ((exe, "sha256"), (dll, "dll_sha256")):
        if (
            path.lstat().st_file_attributes & 1024
            or not path.is_file()
            or path.stat().st_size > 64 * 1024 * 1024
        ):
            raise ValueError
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != profile[key]:
                raise ValueError
    buf = ctypes.create_unicode_buffer(32768)
    handle = ctypes.c_void_p(getattr(sys, "dllhandle", None))
    if not handle.value or not 0 < kernel.GetModuleFileNameW(handle, buf, len(buf)) < len(buf):
        return False
    actual = state()
    return (
        os.path.samefile(buf.value, dll)
        and actual["version"] == "3.14.11"
        and actual["bits"] == 64
        and actual["implementation"] == "cpython"
        and actual["gil"] is True
        and actual["jitAvailable"]
        and actual["jitEnabled"]
    )


def shared_setup():
    verified = False
    try:
        raw = machine_value()
    except (NotImplementedError, ImportError):
        approval = "unsupported"
    except FileNotFoundError:
        approval = "missing"
    except (OSError, ValueError):
        approval = "invalid"
    else:
        try:
            verified = check_base(base_profile(raw))
            approval = "approved"
        except (ValueError, OSError, RecursionError, OverflowError):
            approval = "invalid"
    return {
        "schema": 3,
        "appId": "mining-fleet",
        "roles": ["base"],
        "approval": approval,
        "verified": verified,
    }


def report(desktop=False):
    import importlib.util
    import ssl
    import zlib

    data = state()
    data["sharedSetupV3"] = shared_setup()
    if desktop and sys.platform == "win32" and getattr(sys, "frozen", False):
        data.update(desktop_libraries())
        data["runtimeReason"] = (
            "Verified registered CPython 3.14.11 x64"
            if data["pythonOrigin"] == "registered"
            else "Using the bundled CPython 3.14.11 x64."
        )
    root = Path(__file__).resolve().parent
    data.update(
        ssl=ssl.OPENSSL_VERSION,
        expatAvailable=importlib.util.find_spec("pyexpat") is not None,
        zlib=zlib.ZLIB_RUNTIME_VERSION,
        frozen=bool(getattr(sys, "frozen", False)),
        internalPathsOnly=all(p and Path(p).resolve().is_relative_to(root) for p in sys.path),
        modules=sorted(
            name for name, mod in sys.modules.items() if getattr(mod, "__file__", None)
        ),
    )
    print(json.dumps(data, sort_keys=True))


if __name__ == "__main__":
    report()
