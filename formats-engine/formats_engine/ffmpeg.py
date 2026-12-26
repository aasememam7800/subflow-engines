"""Locate and call the FFmpeg binaries that this engine measures."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Sequence


class FFmpegError(RuntimeError):
    """ffmpeg or ffprobe could not be run, failed, or timed out."""


@dataclass(frozen=True)
class Binaries:
    ffmpeg: str
    ffprobe: str
    version: str
    configuration: str

    @property
    def short_version(self) -> str:
        return self.version.split("-")[0]

    def as_dict(self) -> dict:
        # Names, not paths. A shipped table records which program measured it,
        # and the program's name travels; the directory it happened to sit in on
        # the machine that measured is that machine's, and shipping it makes the
        # package carry a path nobody else has.
        return {
            "ffmpeg": os.path.basename(self.ffmpeg or ""),
            "ffprobe": os.path.basename(self.ffprobe or ""),
            "version": self.version,
            "configuration": self.configuration,
        }


def _env(name: str) -> str | None:
    """The binary override for one tool, prefixed with the engine id.

    `FORMATS_FFMPEG` is the name to use. `FORMATS_ENGINE_FFMPEG` is still read
    so an environment written against the longer prefix keeps working.
    """

    for prefix in ("FORMATS_", "FORMATS_ENGINE_"):
        value = os.environ.get(prefix + name.upper())
        if value:
            return value
    return None


def _content_digest(path: str) -> str:
    """A digest of the binary's bytes, or of its size and mtime when unreadable.

    Hashing a static binary takes a fraction of a second, once per load, which
    is cheaper than reporting a table live for a program that was never
    measured.
    """

    import hashlib

    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        try:
            stat = os.stat(path)
        except OSError:
            return "unreadable"
        return f"stat:{stat.st_size}:{int(stat.st_mtime)}"


def build_identity(binaries) -> str:
    """A fingerprint of the build this engine is pointed at.

    A version string is not an identity: two builds of the same version with a
    different configuration produce different files. The configuration line is
    part of the fingerprint, together with both binaries' versions - ffmpeg and
    ffprobe located separately could otherwise come from two builds and look
    like one. Each binary's content is hashed too: a shim that reports the same
    version and configuration at the same size is a different program, and a
    table measured against the working one must not call it live.
    """

    import hashlib

    parts = [
        str(getattr(binaries, "version", "") or ""),
        str(getattr(binaries, "configuration", "") or ""),
    ]
    for name in ("ffmpeg", "ffprobe"):
        path = getattr(binaries, name, "") or ""
        parts.append(f"{name}:{_content_digest(path)}")
    digest = hashlib.sha256(chr(10).join(parts).encode("utf-8", "replace")).hexdigest()
    return digest[:16]


def _find(name: str, explicit: str | None) -> str:
    candidate = explicit or _env(name)
    if candidate:
        if not os.path.isfile(candidate):
            raise FFmpegError(f"{name} not found at {candidate!r}")
        return candidate
    found = shutil.which(name)
    if not found:
        raise FFmpegError(
            f"{name} is not on PATH; pass --{name} PATH or set "
            f"FORMATS_{name.upper()}"
        )
    return found


def run(
    argv: Sequence[str],
    timeout: float = 60.0,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Run a command, capturing text output. Raises FFmpegError on failure."""

    argv = list(argv)
    try:
        completed = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            text=True,
            # Decode as UTF-8 on every platform. Without this, Windows decodes
            # with the ANSI code page, so an Arabic title in a file's metadata
            # arrives in the error detail as replacement characters - and that
            # detail is what a person reads when a conversion fails.
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"timed out after {timeout}s: {' '.join(argv)}") from exc
    except OSError as exc:
        raise FFmpegError(f"could not run {argv[0]}: {exc}") from exc
    if check and completed.returncode != 0:
        raise FFmpegError(
            f"{os.path.basename(argv[0])} exited {completed.returncode}: "
            + _tail(completed.stderr)
        )
    return completed


def _tail(text: str, lines: int = 8) -> str:
    kept = [line for line in (text or "").strip().splitlines() if line.strip()]
    return " | ".join(kept[-lines:])[:1200]


def locate(ffmpeg: str | None = None, ffprobe: str | None = None) -> Binaries:
    ff = _find("ffmpeg", ffmpeg)
    fp = _find("ffprobe", ffprobe)
    completed = run([ff, "-version"])
    first = completed.stdout.splitlines()[0] if completed.stdout else ""
    parts = first.split()
    version = parts[2] if len(parts) >= 3 else first
    configuration = ""
    for line in completed.stdout.splitlines():
        if line.startswith("configuration:"):
            configuration = line.split(":", 1)[1].strip()
            break
    return Binaries(ffmpeg=ff, ffprobe=fp, version=version, configuration=configuration)
