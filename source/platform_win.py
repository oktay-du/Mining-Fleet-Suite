"""Windows process ownership for the mining worker."""

import ctypes
import os
from ctypes import wintypes
from pathlib import Path


class JobLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong),
        ("job_time", ctypes.c_longlong),
        ("flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("max_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class JobMemoryLimits(ctypes.Structure):
    _fields_ = [
        ("basic", JobLimits),
        ("io_counters", ctypes.c_ulonglong * 6),
        ("memory_limits_and_peaks", ctypes.c_size_t * 4),
    ]


def own_miner_processes():
    """Put this worker and its future children in a kill-on-close job."""
    if os.name != "nt":
        raise OSError("Windows job objects required")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())

    limits = JobMemoryLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (
        kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())
    ):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        raise ctypes.WinError(error)
    # Keep the non-inheritable job handle open until this process exits.


def boot_identity():
    if os.name != "nt":
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    import ctypes
    import uuid

    # The Windows boot GUID is stable for this boot and requires no WMI query.
    system_boot_environment_information = 90
    information = ctypes.create_string_buffer(64)
    size = ctypes.c_ulong()
    query = ctypes.WinDLL("ntdll").NtQuerySystemInformation
    query.argtypes = (
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
    )
    query.restype = ctypes.c_long
    status = query(
        system_boot_environment_information,
        information,
        len(information),
        ctypes.byref(size),
    )
    if status or size.value < 16:
        raise OSError(
            f"Windows boot identifier unavailable (NTSTATUS 0x{status & 0xFFFFFFFF:08x})"
        )
    return str(uuid.UUID(bytes_le=information.raw[:16]))
