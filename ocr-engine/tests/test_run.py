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
    """R5: manifest.json is shipped, and it is what the code generates.

    Three leaves are the process in front of the numbers, not the numbers: measured_at,
    measured_on_note and build_identity_reason are written by whichever machine ran the
    engine, so a foreign machine generates different values for them from identical
    bytes. They are excluded by name and printed; every other leaf is compared, which is
    the same partition the gate's c31 applies, so the suite and the gate end up saying
    the same thing.

    The third exclusion costs something the other two do not: measured_at is excluded
    everywhere, including inside an envelope measured on THIS installation, so a stale
    measured_at on a locally measured row now passes here. That is the price of not asking
    a foreign machine to reproduce a date it never wrote, and it is written down rather
    than left for someone to find by planting one.

    Mutation: leave any other leaf out of step with the generator and this goes red."""
    import json
    from pathlib import Path
    from ocr_engine import create_engine

    machine_derived = ("measured_at", "measured_on_note", "build_identity_reason")

    from ocr_engine.identity import identity as this_installation
    reader = this_installation()

    def compare(shipped_node, generated_node, path, differences, excluded):
        if isinstance(shipped_node, dict) and isinstance(generated_node, dict):
            # An envelope that names another installation publishes that installation's
            # verdict, not this reader's: expires_at is zero days from its own measured
            # day and sample is the sentence saying whose number it is. Those two leaves
            # are the reader's answer about a row this machine did not measure, so they
            # are excluded for that row only - a row measured here is still compared in
            # full, expiry and sample included.
            foreign_row = ("measured_on" in shipped_node
                           and str(shipped_node.get("measured_on") or "") != str(reader or ""))
            for key in sorted(set(shipped_node) | set(generated_node)):
                if key in machine_derived:
                    excluded.add(key)
                    continue
                if foreign_row and key in ("expires_at", "sample"):
                    excluded.add(f"{path}.{key} (envelope measured on "
                                 f"{str(shipped_node.get('measured_on'))[:12]}, not on this "
                                 f"installation)")
                    continue
                here = f"{path}.{key}" if path else key
                if key not in shipped_node or key not in generated_node:
                    differences.append((here,
                                        shipped_node.get(key, "<absent>"),
                                        generated_node.get(key, "<absent>")))
                    continue
                compare(shipped_node[key], generated_node[key], here, differences,
                        excluded)
        elif isinstance(shipped_node, list) and isinstance(generated_node, list):
            if len(shipped_node) != len(generated_node):
                differences.append((path + "[]", len(shipped_node), len(generated_node)))
                return
            for shipped_item, generated_item in zip(shipped_node, generated_node):
                compare(shipped_item, generated_item, path, differences, excluded)
        elif shipped_node != generated_node:
            differences.append((path, shipped_node, generated_node))

    root = Path(__file__).resolve().parent.parent
    shipped = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    generated = create_engine(state_path=str(root / ".cache" / "manifest-state"
                                             / "state.json")).manifest()
    differences, excluded = [], set()
    compare(shipped, json.loads(json.dumps(generated)), "", differences, excluded)
    if excluded:
        print("excluded, not compared: " + ", ".join(sorted(excluded)) + " - each is "
              "written by whichever machine ran the engine, so a foreign machine "
              "generates a different value for it from identical bytes; every other "
              "leaf was compared")
    assert not differences, (
        "manifest.json is stale: run python3 tools/build_manifest.py; differing leaves: "
        + repr(differences[:20]))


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
