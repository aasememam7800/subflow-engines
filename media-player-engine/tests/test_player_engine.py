"""Controller, probe parser, UI model, contract — incl. adversarial.
— سراج"""
import json
import math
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


def test_native_backend_missing_is_named_not_crash(tmp_path):
    with pytest.raises(PlayerError) as exc:
        NativeBackend(library=tmp_path / "nope.dll")
    assert exc.value.code == "backend_missing"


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
    result = probe_file(_make_media(tmp_path))
    assert result["video"][0]["codec"] == "h264"
    assert result["audio"][0]["codec"] == "aac"
    assert 0.5 < result["duration_seconds"] < 2.0


def test_probe_refusals(tmp_path):
    with pytest.raises(PlayerError) as exc:
        probe_file(tmp_path / "missing.mp4")
    assert exc.value.code == "file_not_found"
    bogus = tmp_path / "bogus.mp4"
    bogus.write_bytes(b"not media at all" * 10)
    with pytest.raises(PlayerError) as exc:
        probe_file(bogus)
    assert exc.value.code == "unsupported_media"
    with pytest.raises(PlayerError) as exc:
        probe_file(_make_media(tmp_path), ffprobe="/nonexistent/ffprobe")
    assert exc.value.code in ("probe_failed", "probe_missing")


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
    assert any("DRM" in limit for limit in doc["limits"])
    caps = capabilities(live=True)
    assert caps["live"] is False  # never claims live state
    cost = doc["cost"][0]
    assert cost["cost"]["basis"] == "measured"
    assert cost["samples"]["values"]


def test_contract_run_probe_and_formats(tmp_path):
    media = _make_media(tmp_path)
    result = run({"operation": "probe",
                  "inputs": [{"kind": "media", "path": str(media)}],
                  "outputs_dir": str(tmp_path)})
    assert result["ok"]
    out = result["outputs"][0]
    assert out["verified"] and "sha256:" in out["readback"]
    assert json.loads(Path(out["path"]).read_text())["video"]
    result = run({"operation": "formats", "inputs": [],
                  "outputs_dir": str(tmp_path)})
    assert result["ok"]
    assert "mkv" in result["result"]["containers"]


@pytest.mark.parametrize("job,code", [
    ("not-a-dict", "job_shape"),
    ({"operation": "play"}, "unknown_operation"),
    ({"operation": "probe", "inputs": {}}, "inputs_shape"),
    ({"operation": "formats", "inputs": [1],
      "outputs_dir": "."}, "inputs_unexpected"),
    ({"operation": "probe", "inputs": []}, "outputs_dir_missing"),
    ({"operation": "probe", "inputs": [{"kind": "subtitles"}],
      "outputs_dir": "."}, "inputs_kind"),
    ({"operation": "probe", "inputs": [{"kind": "media"}],
      "outputs_dir": "."}, "inputs_kind"),
])
def test_contract_refusals_by_name(job, code):
    result = run(job)
    assert not result["ok"] and result["error"] == code


def test_contract_cancel_and_hook_failure(tmp_path):
    job = {"operation": "formats", "inputs": [],
           "outputs_dir": str(tmp_path)}
    assert run(job, cancel=lambda: True)["error"] == "cancelled"

    def boom():
        raise RuntimeError("hook died")

    assert run(job, cancel=boom)["error"] == "cancel_hook_failed"
    # A dying progress hook never loses the result.
    result = run(job, progress=lambda event: (_ for _ in ()).throw(
        RuntimeError("progress died")))
    assert result["ok"]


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
