"""Peak memory of this process, on POSIX and on Windows.

The engine's own budget tests measure the peak RSS of a run in a child process.
`resource` is POSIX-only, so asking for it in the child made the probe fail to
import on Windows and the test could not load there at all. One function, two
implementations, and the caller does not need to know which it got.
"""
from __future__ import annotations

import os


def peak_rss_kb() -> int:
    """The highest resident set this process has had, in kilobytes."""
    if os.name == "nt":                       # pragma: no cover - Windows only
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD),
                        ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(),
                                          ctypes.byref(counters), counters.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return int(counters.PeakWorkingSetSize // 1024)

    import resource                            # POSIX
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
