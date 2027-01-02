"""Media Player Engine — Python control layer. — سراج

The controller validates every command above the backend (the same
announced ranges the C++ core enforces), classifies events, and
refuses by name: a missing native library or libmpv is
``backend_missing``, never a crash and never a silent substitution
of another player. Playback is local files; a stream URL opens only
when the host passes one it obtained with the user's consent — the
engine downloads nothing and reaches no network on its own.
"""
from __future__ import annotations

import ctypes
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

ENGINE_ID = "media-player-engine"
DISPLAY_NAME = "Media Player Engine"
VERSION = "0.1.0"

RATE_RANGE = (0.25, 4.0)
VOLUME_RANGE = (0.0, 130.0)
DELAY_RANGE = (-10.0, 10.0)
TRACK_KINDS = ("video", "audio", "subtitle")

STATES = ("idle", "loading", "playing", "paused", "buffering",
          "ended", "error")
EVENT_KINDS = ("state", "position", "duration", "buffering",
               "tracks", "error", "ended")


class PlayerError(Exception):
    """Named refusal: ``code`` is stable, ``detail`` is for humans."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass
class Track:
    id: int
    kind: str
    codec: str = ""
    language: str = ""
    title: str = ""
    selected: bool = False
    width: int = 0
    height: int = 0
    channels: int = 0
    sample_rate: int = 0

    def to_dict(self):
        return dict(self.__dict__)


@dataclass
class Event:
    kind: str
    state: str = "idle"
    value: float = 0.0
    error: str = ""
    message: str = ""

    def to_dict(self):
        return dict(self.__dict__)


def _check_range(name, value, bounds):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) \
            or not bounds[0] <= value <= bounds[1]:
        raise PlayerError(
            "invalid_argument",
            f"{name} must be a finite number in "
            f"[{bounds[0]}, {bounds[1]}], got {value!r}")
    return float(value)


class FakeBackend:
    """In-memory backend for tests and host development.

    It records every command and plays a scripted timeline; it is
    never selected implicitly — the host asks for it by name, and
    ``capabilities`` never claims it can play real media.
    """

    name = "fake"
    plays_real_media = False

    def __init__(self, duration=120.0, tracks=None):
        self.duration = duration
        self.position = 0.0
        self.state = "idle"
        self.commands = []
        self._tracks = tracks or [
            Track(1, "video", "h264", "", "", True, 1280, 720),
            Track(1, "audio", "aac", "ar", "", True, 0, 0, 2, 48000),
            Track(2, "audio", "aac", "en", "", False, 0, 0, 2, 48000),
            Track(1, "subtitle", "subrip", "ar", "", True),
        ]
        self._events = []

    def _emit(self, kind, value=0.0):
        self._events.append(Event(kind, self.state, value))

    def open(self, path):
        self.commands.append(("open", path))
        self.state = "playing"
        self.position = 0.0
        self._emit("state")
        self._emit("duration", self.duration)
        self._emit("tracks")

    def play(self):
        self.commands.append(("play",))
        self.state = "playing"
        self._emit("state")

    def pause(self):
        self.commands.append(("pause",))
        self.state = "paused"
        self._emit("state")

    def stop(self):
        self.commands.append(("stop",))
        self.state = "idle"
        self.position = 0.0
        self._emit("state")

    def seek(self, seconds, relative):
        self.commands.append(("seek", seconds, relative))
        self.position = (self.position + seconds) if relative else seconds
        self.position = max(0.0, min(self.position, self.duration))
        self._emit("position", self.position)

    def set_rate(self, rate):
        self.commands.append(("rate", rate))

    def set_volume(self, percent):
        self.commands.append(("volume", percent))

    def set_mute(self, mute):
        self.commands.append(("mute", bool(mute)))

    def select_track(self, kind, track_id):
        self.commands.append(("track", kind, track_id))
        for t in self._tracks:
            if t.kind == kind:
                t.selected = (t.id == track_id)

    def set_audio_delay(self, seconds):
        self.commands.append(("audio_delay", seconds))

    def set_subtitle_delay(self, seconds):
        self.commands.append(("subtitle_delay", seconds))

    def set_hwdec(self, enabled):
        self.commands.append(("hwdec", bool(enabled)))

    def poll_events(self):
        events, self._events = self._events, []
        return events

    def tracks(self):
        return list(self._tracks)

    def close(self):
        self.commands.append(("close",))


class _SpEvent(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_int), ("state", ctypes.c_int),
                ("value", ctypes.c_double), ("error", ctypes.c_int),
                ("message", ctypes.c_char * 256)]


class _SpTrack(ctypes.Structure):
    _fields_ = [("id", ctypes.c_longlong), ("kind", ctypes.c_int),
                ("codec", ctypes.c_char * 64),
                ("language", ctypes.c_char * 16),
                ("title", ctypes.c_char * 128),
                ("selected", ctypes.c_int), ("width", ctypes.c_int),
                ("height", ctypes.c_int), ("channels", ctypes.c_int),
                ("sample_rate", ctypes.c_int)]


_ERROR_NAMES = {0: "ok", 1: "backend_missing",
                2: "backend_symbol_missing", 3: "invalid_argument",
                4: "invalid_state", 5: "file_not_found",
                6: "unsupported_media", 7: "backend_error"}


def _native_candidates():
    env = os.environ.get("SARDOON_PLAYER_LIB")
    if env:
        yield Path(env)
    here = Path(__file__).resolve().parent
    for name in ("sardoon_player.dll", "libsardoon_player.so",
                 "libsardoon_player.dylib"):
        yield here / "native" / name
        yield here.parent / "native" / "build" / name


class NativeBackend:
    """ctypes binding to the C++ core (which dynamically loads libmpv)."""

    name = "libmpv"
    plays_real_media = True

    def __init__(self, wid=0, hwdec=False, library=None):
        path = Path(library) if library else None
        if path is None:
            for candidate in _native_candidates():
                if candidate.is_file():
                    path = candidate
                    break
        if path is None or not path.is_file():
            raise PlayerError(
                "backend_missing",
                "native player library not found; nothing was "
                "downloaded and no other player was substituted")
        try:
            self._lib = ctypes.CDLL(str(path))
        except OSError as exc:
            raise PlayerError("backend_missing", str(exc)) from exc
        lib = self._lib
        lib.sp_create.restype = ctypes.c_int
        lib.sp_create.argtypes = [ctypes.c_longlong, ctypes.c_int,
                                  ctypes.POINTER(ctypes.c_void_p),
                                  ctypes.c_char_p, ctypes.c_int]
        lib.sp_poll_event.argtypes = [ctypes.c_void_p,
                                      ctypes.POINTER(_SpEvent)]
        lib.sp_get_tracks.argtypes = [ctypes.c_void_p,
                                      ctypes.POINTER(_SpTrack),
                                      ctypes.c_int]
        errbuf = ctypes.create_string_buffer(512)
        handle = ctypes.c_void_p()
        rc = lib.sp_create(int(wid), 1 if hwdec else 0,
                           ctypes.byref(handle), errbuf, 512)
        if rc != 0:
            raise PlayerError(_ERROR_NAMES.get(rc, "backend_error"),
                              errbuf.value.decode("utf-8", "replace"))
        self._handle = handle
        self.state = "idle"
        self.position = -1.0
        self.duration = -1.0

    def _call(self, fn, *args):
        rc = fn(self._handle, *args)
        if rc != 0:
            raise PlayerError(_ERROR_NAMES.get(rc, "backend_error"))
        return rc

    def open(self, path):
        self._call(self._lib.sp_open, str(path).encode("utf-8"))

    def play(self):
        self._call(self._lib.sp_play)

    def pause(self):
        self._call(self._lib.sp_pause)

    def stop(self):
        self._call(self._lib.sp_stop)

    def seek(self, seconds, relative):
        self._lib.sp_seek.argtypes = [ctypes.c_void_p, ctypes.c_double,
                                      ctypes.c_int]
        self._call(self._lib.sp_seek, float(seconds),
                   1 if relative else 0)

    def set_rate(self, rate):
        self._lib.sp_set_rate.argtypes = [ctypes.c_void_p, ctypes.c_double]
        self._call(self._lib.sp_set_rate, float(rate))

    def set_volume(self, percent):
        self._lib.sp_set_volume.argtypes = [ctypes.c_void_p,
                                            ctypes.c_double]
        self._call(self._lib.sp_set_volume, float(percent))

    def set_mute(self, mute):
        self._call(self._lib.sp_set_mute, 1 if mute else 0)

    def select_track(self, kind, track_id):
        self._lib.sp_select_track.argtypes = [ctypes.c_void_p,
                                              ctypes.c_int,
                                              ctypes.c_longlong]
        self._call(self._lib.sp_select_track, TRACK_KINDS.index(kind),
                   int(track_id))

    def set_audio_delay(self, seconds):
        self._lib.sp_set_audio_delay.argtypes = [ctypes.c_void_p,
                                                 ctypes.c_double]
        self._call(self._lib.sp_set_audio_delay, float(seconds))

    def set_subtitle_delay(self, seconds):
        self._lib.sp_set_subtitle_delay.argtypes = [ctypes.c_void_p,
                                                    ctypes.c_double]
        self._call(self._lib.sp_set_subtitle_delay, float(seconds))

    def set_hwdec(self, enabled):
        self._call(self._lib.sp_set_hwdec, 1 if enabled else 0)

    def poll_events(self):
        events = []
        while True:
            raw = _SpEvent()
            if not self._lib.sp_poll_event(self._handle,
                                           ctypes.byref(raw)):
                return events
            kind = EVENT_KINDS[raw.kind] if 0 <= raw.kind < len(
                EVENT_KINDS) else "error"
            state = STATES[raw.state] if 0 <= raw.state < len(
                STATES) else "error"
            self.state = state
            if kind == "position":
                self.position = raw.value
            elif kind == "duration":
                self.duration = raw.value
            events.append(Event(
                kind, state, raw.value,
                _ERROR_NAMES.get(raw.error, "") if raw.error else "",
                raw.message.decode("utf-8", "replace")))

    def tracks(self):
        buf = (_SpTrack * 64)()
        total = self._lib.sp_get_tracks(self._handle, buf, 64)
        out = []
        for raw in buf[:max(0, min(total, 64))]:
            out.append(Track(
                raw.id, TRACK_KINDS[raw.kind] if 0 <= raw.kind < 3
                else "subtitle",
                raw.codec.decode("utf-8", "replace"),
                raw.language.decode("utf-8", "replace"),
                raw.title.decode("utf-8", "replace"),
                bool(raw.selected), raw.width, raw.height,
                raw.channels, raw.sample_rate))
        return out

    def close(self):
        if getattr(self, "_handle", None):
            self._lib.sp_destroy(self._handle)
            self._handle = None


@dataclass
class PlayerController:
    """Host-facing controller: validation + state above any backend."""

    backend: object
    state: str = "idle"
    position: float = -1.0
    duration: float = -1.0
    _listeners: list = field(default_factory=list)

    def on_event(self, listener):
        self._listeners.append(listener)
        return listener

    def _dispatch(self, events):
        for event in events:
            if event.kind == "state":
                self.state = event.state
            elif event.kind == "position":
                self.position = event.value
            elif event.kind == "duration":
                self.duration = event.value
            elif event.kind == "ended":
                self.state = "ended"
            elif event.kind == "error":
                self.state = "error"
            for listener in self._listeners:
                listener(event)
        return events

    def pump(self):
        return self._dispatch(self.backend.poll_events())

    def open(self, path):
        if not isinstance(path, (str, os.PathLike)) or not str(path):
            raise PlayerError("invalid_argument", "path is required")
        text = str(path)
        if "://" not in text and not Path(text).is_file():
            raise PlayerError("file_not_found", text)
        self.backend.open(text)
        self.state = "loading"
        return self.pump()

    def play(self):
        if self.state in ("idle", "error"):
            raise PlayerError("invalid_state",
                              f"cannot play from {self.state}")
        self.backend.play()
        return self.pump()

    def pause(self):
        if self.state not in ("playing", "buffering"):
            raise PlayerError("invalid_state",
                              f"cannot pause from {self.state}")
        self.backend.pause()
        return self.pump()

    def stop(self):
        self.backend.stop()
        self.state = "idle"
        self.position = -1.0
        self.duration = -1.0
        return self.pump()

    def seek(self, seconds, relative=False):
        if isinstance(seconds, bool) \
                or not isinstance(seconds, (int, float)) \
                or not math.isfinite(seconds):
            raise PlayerError("invalid_argument",
                              f"seek target {seconds!r}")
        if not relative and seconds < 0:
            raise PlayerError("invalid_argument",
                              "absolute seek before zero")
        if self.state in ("idle", "error"):
            raise PlayerError("invalid_state",
                              f"cannot seek from {self.state}")
        self.backend.seek(float(seconds), bool(relative))
        return self.pump()

    def set_rate(self, rate):
        self.backend.set_rate(_check_range("rate", rate, RATE_RANGE))

    def set_volume(self, percent):
        self.backend.set_volume(
            _check_range("volume", percent, VOLUME_RANGE))

    def set_mute(self, mute):
        self.backend.set_mute(bool(mute))

    def select_track(self, kind, track_id):
        if kind not in TRACK_KINDS:
            raise PlayerError("invalid_argument", f"track kind {kind!r}")
        if isinstance(track_id, bool) \
                or not isinstance(track_id, int) or track_id < -1:
            raise PlayerError("invalid_argument",
                              f"track id {track_id!r}")
        if kind == "video" and track_id == -1:
            raise PlayerError("invalid_argument",
                              "video track cannot be switched off")
        known = [t for t in self.backend.tracks() if t.kind == kind]
        if track_id != -1 and known \
                and track_id not in {t.id for t in known}:
            raise PlayerError("unknown_track",
                              f"{kind} track {track_id} not in media")
        self.backend.select_track(kind, track_id)

    def set_audio_delay(self, seconds):
        self.backend.set_audio_delay(
            _check_range("audio_delay", seconds, DELAY_RANGE))

    def set_subtitle_delay(self, seconds):
        self.backend.set_subtitle_delay(
            _check_range("subtitle_delay", seconds, DELAY_RANGE))

    def set_hwdec(self, enabled):
        self.backend.set_hwdec(bool(enabled))

    def tracks(self, kind=None):
        rows = self.backend.tracks()
        return [t for t in rows if kind is None or t.kind == kind]

    def close(self):
        self.backend.close()
        self.state = "idle"
