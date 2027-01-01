"""Bounded, read-only discovery of local Mining Fleet programs."""

import ctypes
import os
import time
from collections import deque
from pathlib import Path

EXE = "MiningFleet.exe"
MARK = ".mining-fleet.json"
SKIP = {
    "$recycle.bin",
    "system volume information",
    "recovery",
    "winsxs",
    "node_modules",
    "__pycache__",
    "cache",
    "caches",
    "temp",
    "packages",
    "windowsapps",
    "installer",
    "windows.old",
    "programdata",
}
BACKUPS = (".previous", ".vorher")


def volumes():
    if os.name != "nt":
        return []
    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    drives = [f"{chr(65 + n)}:\\" for n in range(26) if mask & (1 << n)]
    return [Path(d) for d in drives if kernel.GetDriveTypeW(d) == 3]


def safe(p):
    return (
        p.is_absolute()
        and not str(p).startswith("\\\\")
        and ".." not in p.parts
        and not any(
            q.is_symlink() or getattr(q.lstat(), "st_file_attributes", 0) & 1024
            for q in (p, *p.parents)
        )
    )


def search(roots, profile, *, limit=18000, seconds=6):
    """Look only at directory entries. Full validation is mandatory before a change."""
    todo = deque()
    seen = set()
    matches = []
    deadline = time.monotonic() + seconds
    for root in roots:
        try:
            if safe(root):
                todo.append(root)
        except OSError:
            continue
    while todo:
        if len(seen) >= limit or time.monotonic() >= deadline:
            return matches, True
        path = todo.popleft()
        if path in seen or path.is_relative_to(profile) or path.name.lower().endswith(BACKUPS):
            continue
        seen.add(path)
        children = []
        program = marker = internal = False
        try:
            with os.scandir(path) as entries:
                for index, entry in enumerate(entries):
                    if index % 256 == 0 and time.monotonic() >= deadline:
                        return matches, True
                    name = entry.name.lower()
                    if name in (EXE.lower(), MARK):
                        if entry.is_file(follow_symlinks=False) and not (
                            getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                            & 1024
                        ):
                            program |= name == EXE.lower()
                            marker |= name == MARK
                    elif entry.is_dir(follow_symlinks=False):
                        if name.startswith(".") or name in SKIP or name.endswith(BACKUPS):
                            continue
                        if path == Path(path.anchor) and name in {
                            "windows",
                            "users",
                            "documents and settings",
                        }:
                            continue
                        if (
                            getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
                            & 1024
                        ):
                            continue
                        if name == "_internal":
                            internal = True
                        elif len(children) + len(todo) < limit:
                            children.append(path / entry.name)
                        else:
                            return matches, True
        except OSError:
            continue
        if program and (marker or internal):
            matches.append(path)
        else:
            todo.extend(children)
    return matches, False
