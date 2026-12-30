"""run() itself: the door the app uses, and the one the suite never opened.

Everything here goes through create_engine().run(), because a defect in the run
call is invisible to a test that only exercises the reader underneath it.
"""
from __future__ import annotations

import json

import pytest

from pathlib import Path

from ocr_engine import create_engine


@pytest.fixture()


def pdf_one_page(tmp_path):
    """A one-page PDF with real text, written the way the gate writes its own."""
    from tools.bench_pdf import gate_pdf
    return gate_pdf(str(tmp_path))


@pytest.fixture()
def engine(tmp_path):
    return create_engine(state_path=str(tmp_path / "state" / "state.json"))


def _read(engine, path, tmp_path, **options):
    extra = options.pop("options", None) or {}
    return engine.run({"job_id": "t", "operation": "read",
                       "inputs": [{"path": str(path)}], "options": {**options, **extra},
                       "outputs_dir": str(tmp_path / "out")},
                      progress=lambda event: None, cancel=lambda: False)


def test_an_image_read_is_verified_from_its_own_files(engine, sample, tmp_path):
    item = sample("latin", "clean")
    result = _read(engine, item["file"], tmp_path, lang="en")
    assert result["status"] == "ok", result["errors"]
    assert len(result["outputs"]) == 2
    for output in result["outputs"]:
        assert output["verified"] is True
        # the readback is a sentence a person reads, carrying the full sha256 and
        # the byte count so the gate can recompute both from the file
        assert "sha256" in output["readback"] and "bytes" in output["readback"]
    text = _output(result, "text").read_text(encoding="utf-8")
    assert text.strip()
    assert item["text"].split()[0] in text


def test_the_text_file_is_written_as_the_bytes_we_meant(engine, sample, tmp_path):
    """Text mode writes CRLF on Windows, and the readback then fails a good read."""
    result = _read(engine, sample("latin", "clean")["file"], tmp_path, lang="en")
    raw = _output(result, "text").read_bytes()
    assert b"\r\n" not in raw
    assert raw.decode("utf-8").endswith("\n")


def test_a_pdf_read_is_verified(engine, pdf_one_page, tmp_path):
    result = _read(engine, pdf_one_page, tmp_path, lang="en")
    assert result["status"] == "ok", result["errors"]
    assert all(output["verified"] for output in result["outputs"])
    document = json.loads(_output(result, "structured").read_text(encoding="utf-8"))
    assert document["schema"] == "ocr/1"
    assert len(document["pages"]) == 1


def test_a_video_read_recovers_the_known_cues(engine, video_en, tmp_path):
    """The band, asked for explicitly, reads the three cues and nothing else.

    The default is the full frame now - the product reads titles and signs, not
    only subtitles - so the band is the caller's choice and this test makes it."""
    result = _read(engine, video_en, tmp_path, lang="en",
                   options={"frame_region": "subtitle_band"})
    assert result["status"] == "ok", result["errors"]
    document = json.loads(_output(result, "structured").read_text(encoding="utf-8"))
    assert document["sampling"]["frame_region"] == "subtitle_band"
    assert len(document["cues"]) == 3, [cue["text"] for cue in document["cues"]]


def test_the_default_frame_region_is_the_whole_frame(engine, video_en, tmp_path):
    """A default that reads only the band misses every title and sign."""
    result = _read(engine, video_en, tmp_path, lang="en")
    assert result["status"] == "ok", result["errors"]
    document = json.loads(_output(result, "structured").read_text(encoding="utf-8"))
    assert document["sampling"]["frame_region"] == "full"


def test_an_unsupported_input_is_named(engine, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("not a picture\n", encoding="utf-8")
    result = _read(engine, path, tmp_path, lang="en")
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "unsupported_input"


def test_a_page_with_no_text_says_so_in_warnings(engine, tmp_path):
    from PIL import Image
    blank = tmp_path / "blank.png"
    Image.new("RGB", (900, 300), (255, 255, 255)).save(blank)
    result = _read(engine, blank, tmp_path, lang="en")
    assert result["status"] == "ok"
    codes = [warning["code"] for warning in result["warnings"]]
    assert "no_text_found" in codes, result["warnings"]
    assert any("empty text" in warning["detail"] or "found nothing" in warning["detail"]
               for warning in result["warnings"])


def test_a_wrong_language_read_is_not_silent(engine, sample, tmp_path):
    """Reading Arabic with the English model gives no text, and an empty read of a
    page that carried ink is a failure with a name, not an ok with a warning: an
    app that writes an empty file and calls it a success is the shape we removed."""
    result = _read(engine, sample("arabic", "clean")["file"], tmp_path, lang="en")
    if result["status"] == "ok":
        # if it did read something, the page must say which model read it
        document = json.loads(_output(result, "structured").read_text(encoding="utf-8"))
        assert "read_with" in document["pages"][0]
    else:
        assert [e["code"] for e in result["errors"]] == ["no_text_read"], result["errors"]


def test_state_is_written_inside_the_directory_it_was_given(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    engine = create_engine(state_path=str(state_dir))
    engine.manifest()
    assert (state_dir / "ocr" / "jobs.jsonl").exists()
    assert not (tmp_path / "ocr").exists(), "state leaked into the parent directory"


def test_the_shipped_manifest_equals_the_generated_one():
    """R5: manifest.json is shipped, and it is what the code generates."""
    import json
    from pathlib import Path
    from ocr_engine import create_engine

    root = Path(__file__).resolve().parent.parent
    shipped = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    generated = create_engine(state_path=str(root / ".cache" / "manifest-state"
                                             / "state.json")).manifest()
    assert shipped == json.loads(json.dumps(generated)), \
        "manifest.json is stale: run python3 tools/build_manifest.py"


def test_a_policy_envelope_expires_from_the_package_anchor_not_from_today():
    """A policy expiry counted from today moves forward daily, so it never
    arrives and the shipped manifest matches the generated one only on the
    day it was built: the suite went red the next morning, unchanged.

    The anchor is the newest recorded_at in measurements.json, which moves when
    a measurement moves and not when the clock does. The branch this came from
    counted from const.POLICY_ANCHOR_DATE; the code anchors on the package, so
    the test reads the anchor the code reads."""
    import datetime

    from ocr_engine import const, envelope, measurements

    number = envelope.policy(1, "cores", rule="one worker per process")
    anchor = datetime.date.fromisoformat(measurements.newest_recorded_at())
    expected = (anchor + datetime.timedelta(days=const.ENVELOPE_DAYS)).isoformat()
    assert number["expires_at"] == expected


def test_a_malformed_inputs_is_a_named_failure_not_a_raise(engine, tmp_path):
    for bad in ("a string", ["a string"], [{"no_path": 1}], 42, None, [None]):
        result = engine.run({"job_id": "bad", "operation": "read",
                             "inputs": bad, "options": {"lang": "en"},
                             "outputs_dir": str(tmp_path / "out")},
                            progress=lambda event: None, cancel=lambda: False)
        assert result["status"] == "failed", (bad, result["status"])
        assert result["errors"][0]["code"] == "bad_job", (bad, result["errors"])


def _output(result, kind):
    """The file this job says it wrote, by kind: the engine names outputs per job
    now, because a fixed name overwrote the previous job's results."""
    for output in result["outputs"]:
        if output["kind"] == kind:
            return Path(output["path"])
    raise AssertionError(f"no {kind} output in {[o['kind'] for o in result['outputs']]}")
