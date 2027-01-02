"""Controller, probe parser, UI model, contract — incl. adversarial.
— سراج"""
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from media_player_engine import (FakeBackend, NativeBackend,
                                 PlayerController, PlayerError,
                                 parse_probe, probe_file)
from media_player_engine.contract import capabilities, manifest, run
from media_player_engine.ui import (BINDING_SPEC, CueSync,
                                    PlayerPanelModel, format_time)

# The test host passes ffprobe explicitly, as the program must:
# resolving it here is the host's job, never the engine's.
FFPROBE = shutil.which("ffprobe")


def controller(tmp_path):
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"fake")
    backend = FakeBackend()
    ctl = PlayerController(backend)
    return ctl, backend, media


def test_open_play_pause_seek_stop(tmp_path):
    ctl, backend, media = controller(tmp_path)
    ctl.open(media)
    assert ctl.state == "playing"
    assert ctl.duration == 120.0
    ctl.pause()
    assert ctl.state == "paused"
    ctl.play()
    ctl.seek(30)
    assert ctl.position == 30
    ctl.seek(-5, relative=True)
    assert ctl.position == 25
    ctl.stop()
    assert ctl.state == "idle" and ctl.position == -1


def test_open_missing_file_refused_by_name(tmp_path):
    ctl, _, _ = controller(tmp_path)
    with pytest.raises(PlayerError) as exc:
        ctl.open(tmp_path / "nope.mkv")
    assert exc.value.code == "file_not_found"


@pytest.mark.parametrize("call", [
    lambda c: c.set_rate(0.1), lambda c: c.set_rate(4.1),
    lambda c: c.set_rate(math.nan), lambda c: c.set_rate("fast"),
    lambda c: c.set_rate(True),
    lambda c: c.set_volume(-1), lambda c: c.set_volume(131),
    lambda c: c.set_volume(math.inf),
    lambda c: c.set_audio_delay(11),
    lambda c: c.set_subtitle_delay(-11),
    lambda c: c.seek(-1), lambda c: c.seek(math.nan),
    lambda c: c.select_track("video", -1),
    lambda c: c.select_track("bogus", 1),
    lambda c: c.select_track("audio", -2),
    lambda c: c.select_track("audio", 99),
    lambda c: c.select_track("audio", True),
])
def test_invalid_commands_refused_by_name(tmp_path, call):
    ctl, backend, media = controller(tmp_path)
    ctl.open(media)
    before = list(backend.commands)
    with pytest.raises(PlayerError) as exc:
        call(ctl)
    assert exc.value.code in ("invalid_argument", "unknown_track")
    assert backend.commands == before  # nothing reached the backend


def test_invalid_state_refusals(tmp_path):
    ctl, _, _ = controller(tmp_path)
    for call in (ctl.play, ctl.pause, lambda: ctl.seek(1)):
        with pytest.raises(PlayerError) as exc:
            call()
        assert exc.value.code == "invalid_state"


def test_track_selection_and_off(tmp_path):
    ctl, backend, media = controller(tmp_path)
    ctl.open(media)
    ctl.select_track("audio", 2)
    assert [t.id for t in ctl.tracks("audio") if t.selected] == [2]
    ctl.select_track("subtitle", -1)
    assert not any(t.selected for t in ctl.tracks("subtitle"))


def test_probe_parser_classifies_and_invents_nothing():
    payload = {
        "format": {"format_name": "matroska,webm", "duration": "12.5",
                   "size": "1000"},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264",
             "width": 1280, "height": 720,
             "avg_frame_rate": "30000/1001", "tags": {},
             "disposition": {"default": 1}},
            {"index": 1, "codec_type": "audio", "codec_name": "aac",
             "channels": 2, "sample_rate": "48000",
             "tags": {"language": "ar"}},
            {"index": 2, "codec_type": "subtitle",
             "codec_name": "subrip", "tags": {}},
            "garbage",
        ],
    }
    result = parse_probe(payload)
    assert result["container"] == "matroska,webm"
    assert result["duration_seconds"] == 12.5
    assert result["video"][0]["fps"] == 29.97
    assert result["audio"][0]["language"] == "ar"
    assert result["subtitle"][0]["language"] == ""  # not invented
    with pytest.raises(PlayerError):
        parse_probe(["not", "a", "dict"])


def _make_media(tmp_path, name="clip.mp4"):
    target = tmp_path / name
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
         "testsrc=size=320x180:rate=15:duration=1", "-f", "lavfi",
         "-i", "sine=duration=1", "-c:v", "libx264", "-c:a", "aac",
         "-t", "1", "-y", str(target)], check=True)
    return target


def test_probe_real_generated_media(tmp_path):
    result = probe_file(_make_media(tmp_path), ffprobe=FFPROBE)
    assert result["video"][0]["codec"] == "h264"
    assert result["audio"][0]["codec"] == "aac"
    assert 0.5 < result["duration_seconds"] < 2.0


def test_probe_refusals(tmp_path):
    with pytest.raises(PlayerError) as exc:
        probe_file(tmp_path / "missing.mp4", ffprobe=FFPROBE)
    assert exc.value.code == "file_not_found"
    bogus = tmp_path / "bogus.mp4"
    bogus.write_bytes(b"not media at all" * 10)
    with pytest.raises(PlayerError) as exc:
        probe_file(bogus, ffprobe=FFPROBE)
    assert exc.value.code == "unsupported_media"
    with pytest.raises(PlayerError) as exc:
        probe_file(_make_media(tmp_path),
                   ffprobe="/nonexistent/ffprobe")
    assert exc.value.code == "probe_missing"


def test_cue_sync_follows_position():
    sync = CueSync([(0, 2), (2, 4), (6, 8)])
    assert sync.update(0.5) == (0, True)
    assert sync.update(1.0) == (0, False)
    assert sync.update(5.0) == (-1, True)   # gap between cues
    assert sync.update(7.0) == (2, True)
    with pytest.raises(PlayerError):
        CueSync([(3, 1)])


def test_panel_model_rtl_snapshot(tmp_path):
    ctl, _, media = controller(tmp_path)
    panel = PlayerPanelModel(ctl, cues=[(0, 10), (10, 20)])
    ctl.open(media)
    ctl.seek(12)
    snap = panel.snapshot()
    assert snap["direction"] == "rtl"
    assert snap["state_label_ar"] == "بيشتغل"
    assert snap["play_label_ar"] == "إيقاف مؤقت"
    assert snap["current_cue"] == 1
    assert snap["position_label"] == "00:12"
    assert snap["audio_tracks"][0]["label"] == "بدون"
    names = BINDING_SPEC["object_names"].values()
    assert len(set(names)) == len(names)  # automation names unique
    assert format_time(3661) == "1:01:01"
    assert format_time(-1) == "--:--"


def test_manifest_and_capabilities_shapes():
    doc = manifest()
    assert doc["contract_version"] == "1.5"
    assert doc["kind"] == "media-player"
    assert {op["id"] for op in doc["operations"]} == {"probe",
                                                       "formats"}
    assert doc["resources"]["network"] is False
    assert doc["resources"]["downloads"] is False
    assert doc["limits"]["job_id_required"] is False
    assert doc["entry"]["factory"] == "create_engine"
    assert doc["streaming"] is False and doc["translates"] is False
    caps = capabilities(live=True)
    assert caps["live"] is False  # never claims live state
    cost = capabilities()["costs"][0]
    assert cost["cost"]["basis"] == "measured"
    assert cost["samples"]["values"]


def test_contract_run_probe_and_formats(tmp_path):
    media = _make_media(tmp_path)
    result = run({"operation": "probe",
                  "inputs": [{"kind": "media", "path": str(media)}],
                  "options": {"ffprobe": FFPROBE},
                  "state_dir": str(tmp_path / "state"),
                  "outputs_dir": str(tmp_path)})
    assert result["status"] == "ok"
    out = result["outputs"][0]
    assert out["verified"] and "sha256:" in out["readback"]
    assert json.loads(Path(out["path"]).read_text())["video"]
    result = run({"operation": "formats", "inputs": [],
                  "state_dir": str(tmp_path / "state"),
                  "outputs_dir": str(tmp_path)})
    assert result["status"] == "ok"
    assert "mkv" in result["report"]["containers"]
    assert (tmp_path / "state" / "media-player-state.json").is_file()


@pytest.mark.parametrize("job,code", [
    ("not-a-dict", "job_shape"),
    ({"operation": "play"}, "unknown_operation"),
    ({"operation": "probe", "inputs": {}}, "inputs_shape"),
    ({"operation": "formats", "inputs": [1], "state_dir": ".",
      "outputs_dir": "."}, "inputs_unexpected"),
    ({"operation": "probe", "inputs": [], "state_dir": "."},
     "outputs_dir_missing"),
    ({"operation": "probe", "inputs": []}, "state_location_missing"),
    ({"operation": "probe", "inputs": [{"kind": "subtitles"}],
      "state_dir": ".", "outputs_dir": "."}, "inputs_kind"),
    ({"operation": "probe", "inputs": [{"kind": "media"}],
      "state_dir": ".", "outputs_dir": "."}, "inputs_kind"),
])
def test_contract_refusals_by_name(job, code):
    result = run(job)
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == code


def test_contract_cancel_and_hook_failure(tmp_path):
    job = {"operation": "formats", "inputs": [],
           "state_dir": str(tmp_path / "state"),
           "outputs_dir": str(tmp_path)}
    assert run(job, cancel=lambda: True)["status"] == "cancelled"

    def boom():
        raise RuntimeError("hook died")

    assert run(job, cancel=boom)["errors"][0]["code"] == "cancel_hook_failed"
    # A dying progress hook never loses the result.
    result = run(job, progress=lambda event: (_ for _ in ()).throw(
        RuntimeError("progress died")))
    assert result["status"] == "ok"


def test_format_matrix_measurement_is_real():
    payload = json.loads(
        (ROOT / "formats-measurement-2027-01-02.json")
        .read_text(encoding="utf-8"))
    assert payload["summary"]["total"] == 25
    assert payload["summary"]["decoded"] == 25
    assert "device-trial" in payload["method"]
    for row in payload["cases"]:
        assert row["generated"] and row["probed"] and row["decoded"]
        assert row["codecs"]


# --- LibMpvBackend against a recording stub libmpv -----------------
# The stub proves command/event translation only; it plays nothing
# and no test here claims real playback (that is a device trial).

import ctypes

from media_player_engine import LibMpvBackend
from media_player_engine.player import (_MpvEvent, _MpvEventEndFile,
                                        _MpvEventProperty)


class StubLibMpv:
    """Records every libmpv call; serves scripted props/events."""

    def __init__(self, props=None):
        self.calls = []
        self.props = props or {}
        self._queue = []       # (event struct, data struct|None)
        self._buffers = []     # keep string buffers alive

    # -- lifecycle / options --
    def mpv_create(self):
        self.calls.append(("mpv_create",))
        return 0x1234

    def mpv_initialize(self, handle):
        self.calls.append(("mpv_initialize", handle))
        return 0

    def mpv_terminate_destroy(self, handle):
        self.calls.append(("mpv_terminate_destroy", handle))

    def mpv_set_option_string(self, handle, name, value):
        self.calls.append(("option", name.decode(), value.decode()))
        return 0

    def mpv_observe_property(self, handle, reply_id, name, fmt):
        self.calls.append(("observe", name.decode(), fmt))
        return 0

    def mpv_error_string(self, rc):
        return b"stub mpv error"

    def mpv_free(self, ptr):
        self.calls.append(("mpv_free", bool(ptr)))

    # -- commands / properties --
    def mpv_command(self, handle, argv):
        args = []
        index = 0
        while argv[index]:
            args.append(argv[index].decode())
            index += 1
        self.calls.append(("command", tuple(args)))
        return 0

    def mpv_set_property(self, handle, name, fmt, ptr):
        ctype = {3: ctypes.c_int, 4: ctypes.c_int64,
                  5: ctypes.c_double}[fmt]
        value = ctypes.cast(ptr, ctypes.POINTER(ctype)).contents.value
        self.calls.append(("set_property", name.decode(), fmt, value))
        return 0

    def mpv_set_property_string(self, handle, name, value):
        self.calls.append(("set_string", name.decode(),
                           value.decode()))
        return 0

    def mpv_get_property(self, handle, name, fmt, ptr):
        key = name.decode()
        self.calls.append(("get_property", key, fmt))
        if key not in self.props:
            return -10  # MPV_ERROR_PROPERTY_NOT_FOUND-ish
        value = self.props[key]
        if fmt == 1:  # string: hand back a buffer mpv_free releases
            buf = ctypes.create_string_buffer(value.encode())
            self._buffers.append(buf)
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)
                        ).contents.value = ctypes.addressof(buf)
        elif fmt == 3:
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_int)
                        ).contents.value = int(value)
        elif fmt == 4:
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_int64)
                        ).contents.value = int(value)
        elif fmt == 5:
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_double)
                        ).contents.value = float(value)
        return 0

    # -- events --
    def queue_event(self, event_id, data=None, error=0):
        event = _MpvEvent(event_id, error, 0,
                          ctypes.addressof(data) if data else None)
        self._queue.append((event, data))

    def queue_property(self, name, fmt, value):
        ctype = {3: ctypes.c_int, 5: ctypes.c_double}[fmt]
        var = ctype(value)
        name_bytes = name.encode()
        self._buffers.append(name_bytes)
        prop = _MpvEventProperty(name_bytes, fmt,
                                 ctypes.addressof(var))
        self.queue_event(22, prop)
        self._buffers.append(var)

    def mpv_wait_event(self, handle, timeout):
        assert timeout == 0.0  # polling must never block the host
        if not self._queue:
            return 0
        event, data = self._queue.pop(0)
        self._buffers.extend([event, data])  # keep both alive
        return ctypes.addressof(event)


def _track_props():
    rows = [
        ("video", 1, "h264", "", "", True, 1280, 720, 0, 0),
        ("audio", 1, "aac", "ar", "Arabic", True, 0, 0, 2, 48000),
        ("audio", 2, "aac", "en", "", False, 0, 0, 2, 48000),
        # libmpv reports subtitle tracks as type "sub" (device
        # trial 2027-01-02); the engine must map it, not drop it.
        ("sub", 1, "subrip", "ar", "", True, 0, 0, 0, 0),
    ]
    props = {"track-list/count": len(rows), "duration": 120.0}
    for i, (kind, tid, codec, lang, title, sel, w, h, ch, sr) \
            in enumerate(rows):
        p = f"track-list/{i}/"
        props.update({p + "type": kind, p + "id": tid,
                      p + "codec": codec, p + "lang": lang,
                      p + "title": title, p + "selected": sel,
                      p + "demux-w": w, p + "demux-h": h,
                      p + "demux-channel-count": ch,
                      p + "demux-samplerate": sr})
    return props


def _stub_controller(tmp_path, props=None):
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"fake")
    stub = StubLibMpv(_track_props() if props is None else props)
    backend = LibMpvBackend(wid=4242, hwdec=True, _lib=stub)
    return PlayerController(backend), backend, stub, media


def test_libmpv_options_before_initialize_and_observed():
    stub = StubLibMpv()
    backend = LibMpvBackend(wid=99, hwdec=False, _lib=stub)
    assert backend.name == "libmpv" and backend.plays_real_media
    kinds = [c[0] for c in stub.calls]
    assert kinds[0] == "mpv_create"
    assert kinds.index("mpv_initialize") > max(
        i for i, k in enumerate(kinds) if k == "option")
    options = {c[1]: c[2] for c in stub.calls if c[0] == "option"}
    assert options["wid"] == "99"
    assert options["hwdec"] == "no"  # announced, never forced
    assert options["config"] == "no"
    assert options["terminal"] == "no"
    assert options["osc"] == "no"
    assert options["ytdl"] == "no"  # no network reach
    observed = [c[1] for c in stub.calls if c[0] == "observe"]
    assert observed == ["time-pos", "duration", "pause",
                        "paused-for-cache"]
    backend.close()
    backend.close()  # idempotent
    assert [c for c in stub.calls
            if c[0] == "mpv_terminate_destroy"] == [
        ("mpv_terminate_destroy", 0x1234)]


def test_libmpv_missing_is_named_not_crash(tmp_path, monkeypatch):
    with pytest.raises(PlayerError) as exc:
        LibMpvBackend(library=tmp_path / "nope.dll")
    assert exc.value.code == "backend_missing"
    monkeypatch.setenv("MEDIA_PLAYER_LIBMPV",
                       str(tmp_path / "absent" / "mpv-2.dll"))
    with pytest.raises(PlayerError) as exc:
        LibMpvBackend()
    assert exc.value.code == "backend_missing"
    # Declared compatibility alias, same class.
    assert NativeBackend is LibMpvBackend


def test_libmpv_symbol_missing_names_symbols():
    class Partial:
        def mpv_create(self):
            return 1

    with pytest.raises(PlayerError) as exc:
        LibMpvBackend(_lib=Partial())
    assert exc.value.code == "backend_symbol_missing"
    assert "mpv_initialize" in exc.value.detail
    assert "mpv_wait_event" in exc.value.detail
    assert "mpv_create" not in exc.value.detail
    # A real library without mpv symbols is refused the same way.
    for name in ("libc.so.6", "msvcrt.dll", "libSystem.B.dylib"):
        try:
            real = ctypes.CDLL(name)
        except OSError:
            continue
        with pytest.raises(PlayerError) as exc:
            LibMpvBackend(_lib=real)
        assert exc.value.code == "backend_symbol_missing"
        break


def test_libmpv_command_translation(tmp_path):
    ctl, backend, stub, media = _stub_controller(tmp_path)
    ctl.open(media)
    assert ("command", ("loadfile", str(media), "replace")) \
        in stub.calls
    assert ctl.state == "loading"
    stub.queue_event(8)  # FILE_LOADED
    events = ctl.pump()
    assert [e.kind for e in events] == ["tracks", "duration",
                                        "state"]
    assert ctl.state == "playing" and ctl.duration == 120.0
    stub.calls.clear()
    ctl.pause()
    ctl.play()
    ctl.seek(30)
    ctl.seek(-5, relative=True)
    ctl.set_rate(1.5)
    ctl.set_volume(80)
    ctl.set_mute(True)
    ctl.select_track("audio", 2)
    ctl.select_track("subtitle", -1)
    ctl.set_audio_delay(0.25)
    ctl.set_subtitle_delay(-0.5)
    ctl.set_hwdec(True)
    ctl.set_hwdec(False)
    ctl.stop()
    assert ("set_property", "pause", 3, 1) in stub.calls
    assert ("set_property", "pause", 3, 0) in stub.calls
    assert ("command", ("seek", "30", "absolute")) in stub.calls
    assert ("command", ("seek", "-5", "relative")) in stub.calls
    assert ("set_property", "speed", 5, 1.5) in stub.calls
    assert ("set_property", "volume", 5, 80.0) in stub.calls
    assert ("set_string", "mute", "yes") in stub.calls
    assert ("set_string", "aid", "2") in stub.calls
    assert ("set_string", "sid", "no") in stub.calls
    assert ("set_property", "audio-delay", 5, 0.25) in stub.calls
    assert ("set_property", "sub-delay", 5, -0.5) in stub.calls
    assert ("set_string", "hwdec", "auto-safe") in stub.calls
    assert ("set_string", "hwdec", "no") in stub.calls
    assert ("command", ("stop",)) in stub.calls
    assert ctl.state == "idle"


def test_libmpv_tracks_from_track_list_and_strings_freed(tmp_path):
    ctl, backend, stub, media = _stub_controller(tmp_path)
    ctl.open(media)
    stub.queue_event(8)
    ctl.pump()
    tracks = ctl.tracks()
    assert [(t.kind, t.id, t.codec) for t in tracks] == [
        ("video", 1, "h264"), ("audio", 1, "aac"),
        ("audio", 2, "aac"), ("subtitle", 1, "subrip")]
    video, arabic = tracks[0], tracks[1]
    assert (video.width, video.height, video.selected) == \
        (1280, 720, True)
    assert (arabic.language, arabic.title, arabic.channels,
            arabic.sample_rate) == ("ar", "Arabic", 2, 48000)
    frees = [c for c in stub.calls if c[0] == "mpv_free"]
    assert len(frees) >= 16 and all(c[1] for c in frees)
    # Cached: a second read issues no new libmpv calls, and track
    # selection updates the cached selected flags.
    stub.calls.clear()
    assert ctl.tracks() == tracks and stub.calls == []
    ctl.select_track("audio", 2)
    assert [t.id for t in ctl.tracks("audio") if t.selected] == [2]


def test_libmpv_event_translation(tmp_path):
    ctl, backend, stub, media = _stub_controller(tmp_path)
    ctl.open(media)
    stub.queue_event(6)   # START_FILE
    stub.queue_event(8)   # FILE_LOADED
    stub.queue_property("time-pos", 5, 12.5)
    stub.queue_property("duration", 5, 120.0)
    ctl.pump()
    assert ctl.state == "playing" and ctl.position == 12.5
    stub.queue_property("paused-for-cache", 3, 1)
    events = ctl.pump()
    assert [e.kind for e in events] == ["buffering"]
    assert ctl.state == "buffering"
    stub.queue_property("paused-for-cache", 3, 0)
    ctl.pump()
    assert ctl.state == "playing"
    stub.queue_property("pause", 3, 1)
    ctl.pump()
    assert ctl.state == "paused"
    stub.queue_property("pause", 3, 0)
    stub.queue_event(20)  # SEEK: no host event, no state damage
    stub.queue_event(21)  # PLAYBACK_RESTART: position re-announced
    events = ctl.pump()
    assert ctl.state == "playing"
    assert [e.kind for e in events] == ["state", "position"]
    stub.queue_event(7, _MpvEventEndFile(0, 0, 0, 0, 0))  # EOF
    events = ctl.pump()
    assert [e.kind for e in events] == ["ended"]
    assert ctl.state == "ended"


def test_libmpv_end_file_error_is_named(tmp_path):
    ctl, backend, stub, media = _stub_controller(tmp_path)
    ctl.open(media)
    stub.queue_event(8)
    ctl.pump()
    stub.queue_event(7, _MpvEventEndFile(4, -13, 0, 0, 0),
                     error=-13)
    events = ctl.pump()
    assert events[0].kind == "error"
    assert events[0].error == "unsupported_media"
    assert events[0].message == "stub mpv error"
    assert ctl.state == "error"
    with pytest.raises(PlayerError) as exc:
        ctl.play()
    assert exc.value.code == "invalid_state"


@pytest.mark.parametrize("call", [
    lambda c: c.set_rate(math.nan), lambda c: c.set_rate(4.1),
    lambda c: c.set_volume(math.inf), lambda c: c.set_volume(-1),
    lambda c: c.set_audio_delay(11),
    lambda c: c.set_subtitle_delay(math.nan),
    lambda c: c.seek(math.nan), lambda c: c.seek(-1),
    lambda c: c.select_track("audio", 99),
    lambda c: c.select_track("bogus", 1),
    lambda c: c.select_track("video", -1),
])
def test_libmpv_invalid_never_reaches_libmpv(tmp_path, call):
    ctl, backend, stub, media = _stub_controller(tmp_path)
    ctl.open(media)
    stub.queue_event(8)
    ctl.pump()
    ctl.tracks()  # populate the cache the known-track check reads
    stub.calls.clear()
    with pytest.raises(PlayerError) as exc:
        call(ctl)
    assert exc.value.code in ("invalid_argument", "unknown_track")
    assert stub.calls == []  # zero calls reached libmpv


def test_libmpv_wrong_state_and_closed_never_reach_libmpv(tmp_path):
    ctl, backend, stub, media = _stub_controller(tmp_path)
    stub.calls.clear()
    for call in (ctl.play, ctl.pause, lambda: ctl.seek(1),
                 lambda: ctl.open(tmp_path / "missing.mkv")):
        with pytest.raises(PlayerError):
            call()
    assert stub.calls == []
    # Backend-level validation is a second wall, same refusal names.
    for call in (lambda: backend.set_rate(math.nan),
                 lambda: backend.set_volume(131),
                 lambda: backend.select_track("video", -1),
                 lambda: backend.seek(-1, False)):
        with pytest.raises(PlayerError) as exc:
            call()
        assert exc.value.code in ("invalid_argument",
                                  "invalid_state")
    assert stub.calls == []
    backend.close()
    stub.calls.clear()
    with pytest.raises(PlayerError) as exc:
        backend.open(str(media))
    assert exc.value.code == "invalid_state"
    assert stub.calls == []


def test_fake_backend_is_test_only_and_no_native_shipped():
    assert FakeBackend.name == "fake"
    assert FakeBackend.plays_real_media is False
    assert "native" not in manifest()["shipped_paths"]
    assert not (ROOT / "native").exists()


def test_probe_without_explicit_ffprobe_refused_despite_path(
        tmp_path, monkeypatch):
    # Adversarial: ffprobe IS on PATH (and in the environment) in
    # this test environment, and the engine must still refuse —
    # the host program's FFmpeg, explicit path only.
    assert FFPROBE  # premise: a PATH lookup would have succeeded
    media = _make_media(tmp_path)
    monkeypatch.setenv("FFPROBE", FFPROBE)
    with pytest.raises(PlayerError) as exc:
        probe_file(media)
    assert exc.value.code == "probe_missing"
    with pytest.raises(PlayerError) as exc:
        probe_file(media, ffprobe=str(tmp_path / "no-ffprobe"))
    assert exc.value.code == "probe_missing"
    result = run({"operation": "probe",
                  "inputs": [{"kind": "media", "path": str(media)}],
                  "state_dir": str(tmp_path / "state"),
                  "outputs_dir": str(tmp_path)})
    assert result["errors"][0]["code"] == "probe_missing"
    assert not (tmp_path / "probe.json").exists()  # nothing ran
    from media_player_engine.__main__ import main
    assert main(["probe", str(media)]) == 2
    assert main(["probe", str(media), "--ffprobe", FFPROBE]) == 0


def test_probe_non_utf8_locale_arabic_title(tmp_path):
    # Mohamed repro: Arabic title + LC_ALL=C must not crash.
    import os, subprocess, sys
    media = tmp_path / "titled.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "testsrc=duration=1:size=64x64:rate=5",
                    "-metadata", "title=قصة عربية", str(media)],
                   check=True)
    code = ("from media_player_engine.probe import probe_file;"
            f"r=probe_file({str(media)!r}, ffprobe={FFPROBE!r});"
            "print(r['tracks'][0]['codec'])")
    env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0")
    out = subprocess.run([sys.executable, "-X", "utf8=0", "-c", code],
                         capture_output=True, text=True, env=env,
                         cwd=str(ROOT))
    assert out.returncode == 0 and "h264" in out.stdout, out.stderr[-500:]


def test_playable_by_declaration_checks_codecs():
    from media_player_engine.probe import parse_probe
    bad = parse_probe({"format": {}, "streams": [
        {"codec_type": "video", "codec_name": "unknowncodec"}]})
    assert bad["playable_by_declaration"] is False
    good = parse_probe({"format": {}, "streams": [
        {"codec_type": "video", "codec_name": "h264"}]})
    assert good["playable_by_declaration"] is True


def test_output_unwritable_named_refusal(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    result = run({"operation": "formats", "inputs": [],
                  "state_dir": str(tmp_path / "state"),
                  "outputs_dir": str(blocker / "sub")})
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "output_unwritable"


def test_cli_formats_writes_nothing_to_cwd(tmp_path, monkeypatch):
    from media_player_engine.__main__ import main
    monkeypatch.chdir(tmp_path)
    assert main(["formats"]) == 0
    assert not (tmp_path / "formats.json").exists()


def test_probe_cancel_kills_ffprobe_within_bound(tmp_path):
    # A fake ffprobe that sleeps 30 s: cancel must kill it and
    # return the named refusal well inside the declared 1000 ms,
    # not hold the caller for the probe timeout.
    import stat
    import time
    from media_player_engine.probe import probe_file
    from media_player_engine.player import PlayerError
    import os
    import sys
    sleeper = tmp_path / "sleeper.py"
    sleeper.write_text("import time; time.sleep(30)\n")
    if os.name == "nt":
        fake = tmp_path / "ffprobe.bat"
        fake.write_text(f'@"{sys.executable}" "{sleeper}"\r\n')
    else:
        fake = tmp_path / "ffprobe"
        fake.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{sleeper}"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"x")
    start = time.monotonic()
    try:
        probe_file(media, ffprobe=str(fake), timeout=30,
                   cancel=lambda: time.monotonic() - start > 0.1)
        raise AssertionError("cancelled probe returned")
    except PlayerError as exc:
        assert exc.code == "cancelled", exc.code
    assert time.monotonic() - start < 1.0


def test_formats_cost_row_measured_on_formats_not_probe():
    from media_player_engine.contract import capabilities
    rows = {r["operation"]: r for r in capabilities()["costs"]}
    assert rows["formats"]["samples"]["values"] != \
        rows["probe"]["samples"]["values"]
    assert rows["formats"]["cost"]["value"] != \
        rows["probe"]["cost"]["value"]
    assert "formats" in rows["formats"]["cost"]["sample"]
