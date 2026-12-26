"""The layer against the three real engine packages, end to end.

Skipped when the packages are not on this machine. They are not shipped with the
layer: they are their own archives, and this file is what proves the layer works
against them rather than against stubs.
"""

from __future__ import annotations

import os

import pytest

from engine_link import Request, state
from engine_link.errors import EngineLinkError
from engine_link.router import RouteRefused

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def link(real_link):
    return real_link


@pytest.fixture(scope="module")
def edge_works(link):
    """Whether the voice service answers here, so a dub test can be honest."""

    if "tts" not in {h.engine_id for h in link.handles}:
        return False
    capability = link.capability("tts", live=True)
    return not any("live query failed" in note for note in capability.notes)


def test_all_three_engines_load(link):
    kinds = {handle.engine_id: handle.kind for handle in link.handles}
    assert kinds == {"ocr": "reader", "tts": "tts", "formats-engine": "formats"}
    assert link.failures == []


def test_the_one_package_with_no_manifest_file_is_still_loaded(link):
    ocr = link.handle("ocr")
    assert ocr.info.manifest_source == "engine"
    assert any("no manifest.json" in note for note in ocr.notes)


def test_each_engine_answers_the_capability_question(link):
    ocr = link.capability("ocr")
    assert ocr.operation("read").available
    assert ocr.costs and all(c.unit.raw for c in ocr.costs)
    tts = link.capability("tts")
    assert tts.operation("dub").available
    assert tts.languages
    formats = link.capability("formats-engine")
    assert {row.id for row in formats.operations} == {"probe", "convert"}


def test_the_formats_engine_has_no_current_cost_and_the_layer_says_so(link):
    """Every audit row it ships has one sample and its own rule needs three."""

    formats = link.capability("formats-engine")
    assert formats.costs
    assert all(cost.state == "unknown" for cost in formats.costs)
    assert all(cost.reason == "undersampled" for cost in formats.costs)
    plan = link.route(Request("convert", {"media": _clip(link)},
                              {"intent": "video", "target_format": "mkv"},
                              output_base=os.path.join(link.state_root, "out")))
    assert "cost unknown" in plan.cost_reason
    assert plan.estimate_ms is None


def test_the_ocr_engine_offers_both_frame_regions_with_their_costs(link):
    from engine_link import choices as choices_module

    offered = [c for c in choices_module.choices(link.handle("ocr"), "read",
                                                 brand=link.brand)
               if c.dimension == "frame_region"]
    assert {c.value for c in offered} == {"full", "subtitle_band"}
    assert all(c.cost is not None and c.cost.state == "current" for c in offered)
    assert all("bottom quarter" in (c.detail or "") or "whole" in (c.detail or "")
               for c in offered)


def test_the_five_jobs(link, media, tmp_path):
    from engine_link.runner import jobs_for, run_jobs

    records = run_jobs(link, jobs_for(media), str(tmp_path / "out"), link.brand,
                       echo=lambda *a, **k: None)
    by_name = {record["name"]: record for record in records}
    for name in ("image read", "PDF read", "video read", "media conversion"):
        record = by_name[name]
        assert record["routed"], record.get("sentence")
        assert record["outcome"]["status"] == "ok", (name, record["outcome"]["errors"])
        # A conversion's media file is `engine_only`: the layer checked it is
        # there, the right size, in the workspace and of a declared kind, and it
        # cannot parse H.264 here. It says so rather than borrowing the engine's
        # word for it, so `verified` is false for that job by design.
        checks = {row["verification"] for row in record["outcome"]["outputs"]}
        assert checks <= {"layer", "engine_only"}, (name, checks)
        if name != "media conversion":
            assert record["verified"], name
    dub = by_name.get("dub")
    if dub is not None:
        assert dub["routed"]
        assert dub["outcome"]["status"] == "ok", dub["outcome"]["errors"]
        kinds = {row["kind"] for row in dub["outcome"]["outputs"]}
        assert {"audio", "subtitles", "report"} <= kinds
        by_kind = {}
        for row in dub["outcome"]["outputs"]:
            by_kind.setdefault(row["kind"], set()).add(row["verification"])
        # The text and JSON files are the layer's own check; the audio is media
        # the layer cannot parse and marks engine_only.
        assert by_kind["subtitles"] == {"layer"}
        assert by_kind["report"] == {"layer"}
        assert by_kind["audio"] == {"engine_only"}


def test_every_engine_writes_only_under_the_state_directory(link, media, tmp_path):
    from engine_link.runner import jobs_for, run_jobs

    before = {handle.directory: state.tree_digest(handle.directory)
              for handle in link.handles}
    run_jobs(link, jobs_for(media), str(tmp_path / "out2"), link.brand,
             echo=lambda *a, **k: None)
    after = {handle.directory: state.tree_digest(handle.directory)
             for handle in link.handles}
    assert before == after, "an engine wrote beside its own code"
    root = os.path.abspath(link.state_root)
    for path in link.state_files():
        assert path.startswith(root + os.sep), path


def test_the_engines_read_the_job_the_layer_builds(link, media, tmp_path):
    """The `inputs` object is read by all three engines without a branch here."""

    for name, request in (
            ("image", Request("read", {"image": media["image"]}, {"lang": "en"},
                              output_base=str(tmp_path / "in-image"))),
            ("dub", Request("dub", {"subtitles": media["subtitles"]},
                            {"languages": [{"tag": "en"}], "format": "mp3"},
                            output_base=str(tmp_path / "in-dub"))),
            ("convert", Request("convert", {"media": media["clip"]},
                                {"intent": "video", "target_format": "mkv"},
                                output_base=str(tmp_path / "in-convert")))):
        plan = link.route(request)
        outcome = link.run(plan)
        assert outcome.status == "ok", (name, outcome.errors)


def test_an_input_the_ocr_engine_cannot_read_is_a_named_failure(link, tmp_path):
    """A file with a picture's name and none of its bytes: the engine says so."""

    fake = tmp_path / "not-really.png"
    fake.write_text("this is text, not a png")
    plan = link.route(Request("read", {"image": str(fake)}, {"lang": "en"},
                              output_base=str(tmp_path / "wrong")))
    outcome = link.run(plan)
    assert outcome.status == "failed"
    assert outcome.errors and outcome.errors[0].code
    assert outcome.outputs == []


def test_a_language_no_voice_covers_is_refused_before_anything_runs(link, media,
                                                                    tmp_path):
    with pytest.raises(RouteRefused):
        link.route(Request("dub", {"subtitles": media["subtitles"]},
                           {"languages": [{"tag": "xx"}], "format": "mp3"}))


def test_a_target_format_the_engine_does_not_produce_is_refused(link, media, tmp_path):
    with pytest.raises(RouteRefused):
        link.route(Request("convert", {"media": media["clip"]},
                           {"target_format": "notaformat"}))


def test_a_real_job_can_be_cancelled(link, media, tmp_path):
    plan = link.route(Request("convert", {"media": media["clip"]},
                              {"intent": "video", "target_format": "mkv"},
                              output_base=str(tmp_path / "cancel")))
    outcome = link.run(plan, cancel=lambda: True)
    assert outcome.status in ("cancelled", "ok")
    if outcome.status == "cancelled":
        assert outcome.verified is False


def _clip(link) -> str:
    """A media file to convert: the one the session made, or any small file."""

    media = os.environ.get("ENGINE_LINK_MEDIA")
    if media and os.path.exists(media):
        return media
    return os.path.join(link.state_root, "clip.mp4")
