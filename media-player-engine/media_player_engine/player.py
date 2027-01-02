"""Media Player Engine — Python control layer. — سراج

libmpv itself is the fast native core and Python only issues it
commands, so ``LibMpvBackend`` talks to the libmpv C API directly
through ctypes — no wrapper layer in between. The controller
validates every command above the backend (rate 0.25-4, volume
0-130, delays +-10 s, known tracks only), classifies events, and
refuses by name: a missing libmpv is ``backend_missing``, never a
crash and never a silent substitution of another player. Playback is local files; a stream URL opens only
when the host passes one it obtained with the user's consent — the
engine downloads nothing and reaches no network on its own.
"""
from __future__ import annotations

import ctypes
import ctypes.util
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


class _MpvEvent(ctypes.Structure):
    _fields_ = [("event_id", ctypes.c_int), ("error", ctypes.c_int),
                ("reply_userdata", ctypes.c_uint64),
                ("data", ctypes.c_void_p)]


class _MpvEventProperty(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("format", ctypes.c_int),
                ("data", ctypes.c_void_p)]


class _MpvEventEndFile(ctypes.Structure):
    _fields_ = [("reason", ctypes.c_int), ("error", ctypes.c_int),
                ("playlist_entry_id", ctypes.c_int64),
                ("playlist_insert_id", ctypes.c_int64),
                ("playlist_insert_num_entries", ctypes.c_int)]


# mpv_format / mpv_event_id / mpv_end_file_reason (libmpv client.h).
_FMT_STRING, _FMT_FLAG, _FMT_INT64, _FMT_DOUBLE = 1, 3, 4, 5
_EV_NONE, _EV_SHUTDOWN = 0, 1
_EV_START_FILE, _EV_END_FILE, _EV_FILE_LOADED = 6, 7, 8
_EV_SEEK, _EV_PLAYBACK_RESTART, _EV_PROPERTY_CHANGE = 20, 21, 22
_END_EOF, _END_STOP, _END_QUIT, _END_ERROR = 0, 2, 3, 4

_REQUIRED_SYMBOLS = (
    "mpv_create", "mpv_initialize", "mpv_terminate_destroy",
    "mpv_set_option_string", "mpv_command", "mpv_set_property",
    "mpv_set_property_string", "mpv_get_property", "mpv_wait_event",
    "mpv_observe_property", "mpv_error_string", "mpv_free",
)

_LIB_NAMES = ("mpv-2.dll", "libmpv-2.dll", "mpv-1.dll",
              "libmpv.so.2", "libmpv.so", "libmpv.dylib")


def _libmpv_candidates():
    """Yield explicit/bundled libmpv paths, most specific first."""
    for var in ("MEDIA_PLAYER_LIBMPV", "SARDOON_PLAYER_LIB"):
        env = os.environ.get(var)
        if env:
            yield Path(env)
            return  # explicit configuration: no silent fallthrough
    here = Path(__file__).resolve().parent
    for base in (here.parent / "runtime", here / "runtime"):
        for name in _LIB_NAMES:
            yield base / name


class LibMpvBackend:
    """Direct ctypes binding to libmpv — Python issues commands only.

    libmpv itself is the fast native core, so there is no wrapper
    layer between it and Python. A missing library is the named
    refusal ``backend_missing`` and a missing symbol
    ``backend_symbol_missing`` naming every absent symbol — never a
    crash, never a download, never a silent fallback to another
    player. ``_lib`` injects a stub library for tests; it proves
    command translation only and never claims real playback.
    """

    name = "libmpv"
    plays_real_media = True

    def __init__(self, wid=0, hwdec=False, library=None, _lib=None):
        self._handle = None
        self.state = "idle"
        self.position = -1.0
        self.duration = -1.0
        self._paused = False
        self._pending = []
        self._tracks_cache = None
        lib = _lib if _lib is not None else self._load(library)
        self._fn = {}
        missing = []
        for symbol in _REQUIRED_SYMBOLS:
            fn = getattr(lib, symbol, None)
            if fn is None:
                missing.append(symbol)
            else:
                self._fn[symbol] = fn
        if missing:
            raise PlayerError(
                "backend_symbol_missing",
                "libmpv is missing required symbol(s): "
                + ", ".join(missing))
        self._lib = lib
        self._signatures()
        handle = self._fn["mpv_create"]()
        if not handle:
            raise PlayerError("backend_error", "mpv_create failed")
        self._handle = handle
        try:
            options = []
            if wid:
                options.append(("wid", str(int(wid))))
            options += [
                ("hwdec", "auto-safe" if hwdec else "no"),
                ("config", "no"), ("terminal", "no"), ("osc", "no"),
                ("ytdl", "no"), ("keep-open", "yes"),
                ("input-default-bindings", "no"),
            ]
            for opt_name, opt_value in options:
                self._check(self._fn["mpv_set_option_string"](
                    handle, opt_name.encode(), opt_value.encode()),
                    f"option {opt_name}")
            self._check(self._fn["mpv_initialize"](handle),
                        "mpv_initialize")
            for reply_id, prop, fmt in (
                    (1, "time-pos", _FMT_DOUBLE),
                    (2, "duration", _FMT_DOUBLE),
                    (3, "pause", _FMT_FLAG),
                    (4, "paused-for-cache", _FMT_FLAG)):
                self._check(self._fn["mpv_observe_property"](
                    handle, reply_id, prop.encode(), fmt),
                    f"observe {prop}")
        except BaseException:
            self._fn["mpv_terminate_destroy"](handle)
            self._handle = None
            raise

    @staticmethod
    def _load(library):
        searched = []
        if library:
            candidates = [Path(library)]
            explicit = True
        else:
            candidates = list(_libmpv_candidates())
            explicit = bool(os.environ.get("MEDIA_PLAYER_LIBMPV")
                            or os.environ.get("SARDOON_PLAYER_LIB"))
        for candidate in candidates:
            searched.append(str(candidate))
            if candidate.is_file():
                try:
                    return ctypes.CDLL(str(candidate))
                except OSError as exc:
                    raise PlayerError(
                        "backend_missing",
                        f"libmpv at {candidate} failed to load: {exc}"
                    ) from exc
        if explicit and candidates:
            # An explicitly configured path may be a bare library
            # name the OS loader resolves; anything else is a named
            # refusal, not a fallthrough to another library.
            try:
                return ctypes.CDLL(str(candidates[0]))
            except OSError as exc:
                raise PlayerError(
                    "backend_missing",
                    f"configured libmpv {candidates[0]} not loadable: "
                    f"{exc}; nothing was downloaded and no other "
                    "player was substituted") from exc
        found = ctypes.util.find_library("mpv")
        if found:
            searched.append(found)
            try:
                return ctypes.CDLL(found)
            except OSError as exc:
                raise PlayerError("backend_missing",
                                  f"libmpv {found}: {exc}") from exc
        raise PlayerError(
            "backend_missing",
            "libmpv not found (searched: "
            + ", ".join(searched[:4]) + ", runtime/ beside the "
            "package, system library path); nothing was downloaded "
            "and no other player was substituted")

    def _signatures(self):
        sig = {
            "mpv_create": ([], ctypes.c_void_p),
            "mpv_initialize": ([ctypes.c_void_p], ctypes.c_int),
            "mpv_terminate_destroy": ([ctypes.c_void_p], None),
            "mpv_set_option_string": (
                [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p],
                ctypes.c_int),
            "mpv_command": (
                [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)],
                ctypes.c_int),
            "mpv_set_property": (
                [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int,
                 ctypes.c_void_p], ctypes.c_int),
            "mpv_set_property_string": (
                [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p],
                ctypes.c_int),
            "mpv_get_property": (
                [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int,
                 ctypes.c_void_p], ctypes.c_int),
            "mpv_wait_event": (
                [ctypes.c_void_p, ctypes.c_double], ctypes.c_void_p),
            "mpv_observe_property": (
                [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p,
                 ctypes.c_int], ctypes.c_int),
            "mpv_error_string": ([ctypes.c_int], ctypes.c_char_p),
            "mpv_free": ([ctypes.c_void_p], None),
        }
        for symbol, (argtypes, restype) in sig.items():
            try:
                self._fn[symbol].argtypes = argtypes
                self._fn[symbol].restype = restype
            except (AttributeError, TypeError):
                pass  # injected stub: plain Python callable

    def _error_text(self, rc):
        try:
            text = self._fn["mpv_error_string"](rc)
        except Exception:
            text = None
        if isinstance(text, bytes) and text:
            return text.decode("utf-8", "replace")
        if isinstance(text, str) and text:
            return text
        return f"mpv error {rc}"

    def _check(self, rc, what):
        if rc is not None and rc < 0:
            raise PlayerError("backend_error",
                              f"{what}: {self._error_text(rc)}")
        return rc

    def _require_open(self):
        if not self._handle:
            raise PlayerError("invalid_state", "backend is closed")

    def _command(self, *args):
        self._require_open()
        argv = (ctypes.c_char_p * (len(args) + 1))(
            *[str(a).encode("utf-8") for a in args], None)
        self._check(self._fn["mpv_command"](self._handle, argv),
                    f"command {args[0]}")

    def _set_double(self, prop, value):
        self._require_open()
        var = ctypes.c_double(value)
        self._check(self._fn["mpv_set_property"](
            self._handle, prop.encode(), _FMT_DOUBLE,
            ctypes.addressof(var)), f"set {prop}")

    def _set_flag(self, prop, value):
        self._require_open()
        var = ctypes.c_int(1 if value else 0)
        self._check(self._fn["mpv_set_property"](
            self._handle, prop.encode(), _FMT_FLAG,
            ctypes.addressof(var)), f"set {prop}")

    def _set_string(self, prop, value):
        self._require_open()
        self._check(self._fn["mpv_set_property_string"](
            self._handle, prop.encode(), str(value).encode()),
            f"set {prop}")

    def _get(self, prop, fmt, var):
        if not self._handle:
            return None
        rc = self._fn["mpv_get_property"](
            self._handle, prop.encode(), fmt, ctypes.addressof(var))
        return var.value if rc is not None and rc >= 0 else None

    def _get_double(self, prop):
        return self._get(prop, _FMT_DOUBLE, ctypes.c_double())

    def _get_int64(self, prop):
        return self._get(prop, _FMT_INT64, ctypes.c_int64())

    def _get_flag(self, prop):
        value = self._get(prop, _FMT_FLAG, ctypes.c_int())
        return None if value is None else bool(value)

    def _get_string(self, prop):
        var = ctypes.c_void_p()
        ptr = self._get(prop, _FMT_STRING, var)
        if not ptr:
            return ""
        try:
            raw = ctypes.c_char_p(ptr).value
            return raw.decode("utf-8", "replace") if raw else ""
        finally:
            self._fn["mpv_free"](ptr)

    def _emit_state(self):
        self._pending.append(Event("state", self.state))

    def open(self, path):
        self._command("loadfile", str(path), "replace")
        self.state = "loading"
        self.position = -1.0
        self.duration = -1.0
        self._tracks_cache = None
        self._emit_state()

    def play(self):
        self._require_open()
        if self.state in ("idle", "error"):
            raise PlayerError("invalid_state",
                              f"cannot play from {self.state}")
        self._set_flag("pause", False)
        self._paused = False
        if self.state in ("paused", "ended"):
            self.state = "playing"
            self._emit_state()

    def pause(self):
        self._require_open()
        if self.state not in ("playing", "buffering"):
            raise PlayerError("invalid_state",
                              f"cannot pause from {self.state}")
        self._set_flag("pause", True)
        self._paused = True
        self.state = "paused"
        self._emit_state()

    def stop(self):
        self._command("stop")
        self.state = "idle"
        self.position = -1.0
        self.duration = -1.0
        self._tracks_cache = None
        self._emit_state()

    def seek(self, seconds, relative):
        self._require_open()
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
        text = f"{float(seconds):.6f}".rstrip("0").rstrip(".") or "0"
        self._command("seek", text,
                      "relative" if relative else "absolute")

    def set_rate(self, rate):
        self._set_double("speed",
                         _check_range("rate", rate, RATE_RANGE))

    def set_volume(self, percent):
        self._set_double("volume",
                         _check_range("volume", percent, VOLUME_RANGE))

    def set_mute(self, mute):
        self._set_string("mute", "yes" if mute else "no")

    def select_track(self, kind, track_id):
        self._require_open()
        if kind not in TRACK_KINDS:
            raise PlayerError("invalid_argument", f"track kind {kind!r}")
        if isinstance(track_id, bool) \
                or not isinstance(track_id, int) or track_id < -1:
            raise PlayerError("invalid_argument",
                              f"track id {track_id!r}")
        if kind == "video" and track_id == -1:
            raise PlayerError("invalid_argument",
                              "video track cannot be switched off")
        prop = {"video": "vid", "audio": "aid",
                "subtitle": "sid"}[kind]
        self._set_string(prop, "no" if track_id == -1 else track_id)
        if self._tracks_cache is not None:
            for track in self._tracks_cache:
                if track.kind == kind:
                    track.selected = track.id == track_id

    def set_audio_delay(self, seconds):
        self._set_double(
            "audio-delay",
            _check_range("audio_delay", seconds, DELAY_RANGE))

    def set_subtitle_delay(self, seconds):
        self._set_double(
            "sub-delay",
            _check_range("subtitle_delay", seconds, DELAY_RANGE))

    def set_hwdec(self, enabled):
        self._set_string("hwdec", "auto-safe" if enabled else "no")

    def poll_events(self):
        events, self._pending = self._pending, []
        if not self._handle:
            return events
        for _ in range(1000):  # bounded: never spin on a bad queue
            ptr = self._fn["mpv_wait_event"](self._handle, 0.0)
            if not ptr:
                break
            raw = ctypes.cast(ptr, ctypes.POINTER(_MpvEvent)).contents
            if raw.event_id == _EV_NONE:
                break
            events.extend(self._translate(raw))
        return events

    def _translate(self, raw):
        if raw.event_id == _EV_START_FILE:
            self.state = "loading"
            self._tracks_cache = None
            return [Event("state", self.state)]
        if raw.event_id == _EV_FILE_LOADED:
            self.state = "paused" if self._paused else "playing"
            self._tracks_cache = None
            duration = self._get_double("duration")
            self.duration = -1.0 if duration is None else duration
            return [Event("tracks", self.state),
                    Event("duration", self.state, self.duration),
                    Event("state", self.state)]
        if raw.event_id == _EV_END_FILE:
            reason, error = _END_EOF, raw.error
            if raw.data:
                end = ctypes.cast(
                    raw.data,
                    ctypes.POINTER(_MpvEventEndFile)).contents
                reason, error = end.reason, end.error or raw.error
            self._tracks_cache = None
            if reason == _END_EOF:
                self.state = "ended"
                return [Event("ended", self.state)]
            if reason == _END_ERROR:
                self.state = "error"
                return [Event("error", self.state, 0.0,
                              "unsupported_media",
                              self._error_text(error))]
            if reason in (_END_STOP, _END_QUIT):
                self.state = "idle"
                return [Event("state", self.state)]
            return []
        if raw.event_id == _EV_PLAYBACK_RESTART:
            if self.state == "loading":
                self.state = "paused" if self._paused else "playing"
                return [Event("state", self.state)]
            if self.position >= 0:
                return [Event("position", self.state, self.position)]
            return []
        if raw.event_id == _EV_SHUTDOWN:
            self.state = "idle"
            return [Event("state", self.state)]
        if raw.event_id == _EV_PROPERTY_CHANGE and raw.data:
            return self._property_change(ctypes.cast(
                raw.data, ctypes.POINTER(_MpvEventProperty)).contents)
        return []  # seek and the rest need no host event

    def _property_change(self, prop):
        if not prop.name or not prop.data:
            return []  # property unavailable (e.g. no file loaded)
        name = prop.name.decode("utf-8", "replace")
        if name == "time-pos" and prop.format == _FMT_DOUBLE:
            self.position = ctypes.cast(
                prop.data, ctypes.POINTER(ctypes.c_double)
            ).contents.value
            return [Event("position", self.state, self.position)]
        if name == "duration" and prop.format == _FMT_DOUBLE:
            self.duration = ctypes.cast(
                prop.data, ctypes.POINTER(ctypes.c_double)
            ).contents.value
            return [Event("duration", self.state, self.duration)]
        if name == "pause" and prop.format == _FMT_FLAG:
            self._paused = bool(ctypes.cast(
                prop.data, ctypes.POINTER(ctypes.c_int)).contents.value)
            if self.state in ("playing", "paused", "buffering"):
                self.state = "paused" if self._paused else "playing"
                return [Event("state", self.state)]
            return []
        if name == "paused-for-cache" and prop.format == _FMT_FLAG:
            buffering = bool(ctypes.cast(
                prop.data, ctypes.POINTER(ctypes.c_int)).contents.value)
            if buffering and self.state == "playing":
                self.state = "buffering"
                return [Event("buffering", self.state, -1.0)]
            if not buffering and self.state == "buffering":
                self.state = "playing"
                return [Event("state", self.state)]
            return []
        return []

    def tracks(self):
        if self._tracks_cache is not None:
            return list(self._tracks_cache)
        if not self._handle:
            return []
        count = self._get_int64("track-list/count")
        if not count or count < 0:
            self._tracks_cache = []
            return []
        out = []
        for index in range(count):
            prefix = f"track-list/{index}/"
            kind = self._get_string(prefix + "type")
            if kind == "sub":  # libmpv's name for subtitle tracks
                kind = "subtitle"
            if kind not in TRACK_KINDS:
                continue
            out.append(Track(
                self._get_int64(prefix + "id") or -1,
                kind,
                self._get_string(prefix + "codec"),
                self._get_string(prefix + "lang"),
                self._get_string(prefix + "title"),
                bool(self._get_flag(prefix + "selected")),
                self._get_int64(prefix + "demux-w") or 0,
                self._get_int64(prefix + "demux-h") or 0,
                self._get_int64(prefix + "demux-channel-count") or 0,
                self._get_int64(prefix + "demux-samplerate") or 0,
            ))
        self._tracks_cache = out
        return list(out)

    def close(self):
        if getattr(self, "_handle", None):
            self._fn["mpv_terminate_destroy"](self._handle)
            self._handle = None
            self.state = "idle"


# Declared compatibility alias: older hosts/tests import this name.
NativeBackend = LibMpvBackend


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
            if event.kind in ("state", "buffering"):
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
