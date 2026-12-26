"""Peak memory of this process, on POSIX and on Windows.

The engine's own budget tests measure the peak RSS of a run in a child process.
`resource` is POSIX-only, so asking for it in the child made the probe fail to
import on Windows and the test could not load there at all.

The Windows measurement lives in `windows_peak_rss_kb(windll)`, which takes the
module namespace as a parameter instead of reaching for `ctypes` itself. That is not
decoration: the first version of this file kept the Windows branch inside
`peak_rss_kb` and forgot to return from it, so on Windows a successful call fell
through to `import resource` and died there, while every test on Linux stayed green
because no test could reach the branch. The measurement is now a function a test can
call with a fake namespace, on any platform.
"""
from __future__ import annotations

import os


MEMORY_SYMBOLS = (("psapi", "GetProcessMemoryInfo"),
                  ("kernel32", "K32GetProcessMemoryInfo"))


def resolve_memory_call(windll):
    """The peak-memory function and its name, from whichever module exports it.

    Two exports do this job and which one exists depends on the build: psapi.dll
    exports GetProcessMemoryInfo, and on builds without a loadable psapi the same
    function is kernel32.K32GetProcessMemoryInfo. Asking only for the first made the
    probe raise on the machine. The lookup takes the module namespace rather than
    reaching for ctypes itself, so it can be exercised - and mutated - anywhere.
    """
    for module_name, symbol in MEMORY_SYMBOLS:
        try:
            return getattr(getattr(windll, module_name), symbol), f"{module_name}.{symbol}"
        except (AttributeError, OSError):
            continue
    raise RuntimeError(
        "mem_unavailable: neither psapi.GetProcessMemoryInfo nor "
        "kernel32.K32GetProcessMemoryInfo is available, so peak memory cannot be "
        "measured on this machine")


def bytes_to_kb(value: int) -> int:
    """PeakWorkingSetSize is bytes; every budget in this package is kilobytes."""
    return int(value) // 1024


def windows_peak_rss_kb(windll, ctypes_module=None) -> int:
    """Peak working set on Windows, in kilobytes, from the namespace passed in.

    Returns the measurement. There is no path through this function that does not
    either return a number or raise a named error: falling out of it silently was the
    defect that let a green table sit over a measurement that returned nothing.
    """
    if ctypes_module is None:
        import ctypes as ctypes_module
    ctypes = ctypes_module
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
    call, symbol = resolve_memory_call(windll)
    kernel32 = windll.kernel32
    # GetCurrentProcess returns a pseudo-handle (-1), and ctypes passes an untyped
    # Python int as 32 bits, which truncates it on 64-bit Windows and produces
    # ERROR_INVALID_HANDLE (6). The handle and the structure are declared so the value
    # crosses the boundary at its real width.
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    call.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), wintypes.DWORD]
    call.restype = wintypes.BOOL
    if not call(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise RuntimeError(
            f"mem_unavailable: {symbol} returned 0 "
            f"(GetLastError={kernel32.GetLastError()}), so peak memory cannot be "
            f"measured on this machine")
    return bytes_to_kb(counters.PeakWorkingSetSize)


def peak_rss_kb() -> int:
    """The highest resident set this process has had, in kilobytes.

    On Linux this reads VmHWM from /proc/self/status rather than
    resource.getrusage. ru_maxrss is not reset by fork and exec: a child inherits
    its parent's peak, so a measurement taken in a subprocess of a large parent
    reports the parent's memory. That was not a theoretical worry - a child of a
    parent holding 220 MB reported 235180 kB where the same child of a small parent
    reported 45820 kB, and two different budget tests inside one test run agreed to
    the kilobyte because both were reporting the runner's floor. VmHWM belongs to
    the current address space, so it starts again after exec.

    The Windows path stays as it is: GetProcessMemoryInfo is a real API about this
    process, not an inherited counter.

    Where neither is available - a POSIX without /proc/self/status - this refuses
    with a named reason instead of falling back to getrusage. The old fallback
    returned the parent's peak, which is a number that looks like a measurement and
    is about a different process: on a machine holding 400 MB it reported 419108 kB.
    A named refusal is a limit somebody can see; a wrong number is a limit nobody
    finds until they run it somewhere else.
    """
    if os.name == "nt":                       # pragma: no cover - Windows only
        import ctypes
        return windows_peak_rss_kb(ctypes.windll)

    try:
        with open("/proc/self/status", "r", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1])          # already in kB
    except OSError as exc:
        raise RuntimeError(
            "mem_unavailable: /proc/self/status cannot be read on this platform, so a "
            f"peak that belongs to this process cannot be measured ({exc}); getrusage's "
            "ru_maxrss is not used as a fallback because it survives fork and exec and "
            "would report the parent's peak") from exc

    raise RuntimeError(
        "mem_unavailable: /proc/self/status has no VmHWM line, so a peak that belongs "
        "to this process cannot be measured; getrusage's ru_maxrss is not used as a "
        "fallback because it survives fork and exec and would report the parent's peak")
