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


def test_every_package_now_ships_a_manifest_file(link):
    """OCR used to generate its manifest in code and ship no file; it ships one now.

    The no-file discovery path is still covered, by the stub package with
    `manifest="none"`, because the loader has to keep working for a package that
    has no file to read.
    """

    for handle in link.handles:
        assert handle.info.manifest_source == "file", handle.engine_id
    assert link.handle("ocr").info.contract_version == "1.3"


def test_each_engine_answers_the_capability_question(link):
    ocr = link.capability("ocr")
    assert ocr.operation("read").available
    assert ocr.costs and all(c.unit.raw for c in ocr.costs)
    tts = link.capability("tts")
    assert tts.operation("dub").available
    assert tts.languages
    formats = link.capability("formats-engine")
    assert {row.id for row in formats.operations} == {"probe", "convert"}


def test_the_formats_engine_now_has_measured_costs(link):
    """It used to ship one sample per row against a rule of three, so every cost
    was unknown. The audit has run three passes since, so the numbers are current
    and the layer routes on them; a cost that is not current is still reported as
    unknown rather than shown as a number."""

    formats = link.capability("formats-engine")
    assert formats.costs
    current = [cost for cost in formats.costs if cost.state == "current"]
    assert current, "the audit's three passes should make these current"
    assert all(cost.samples and cost.samples >= cost.needed for cost in current)
    unknown = [cost for cost in formats.costs if cost.state != "current"]
    assert all(cost.reason for cost in unknown), "an unknown cost says why"


def test_the_ocr_engine_offers_both_frame_regions_with_their_costs(link):
    from engine_link import choices as choices_module

    offered = [c for c in choices_module.choices(link.handle("ocr"), "read",
                                                 brand=link.brand)
               if c.dimension == "frame_region"]
    assert {c.value for c in offered} == {"full", "subtitle_band"}
    assert all(c.cost is not None and c.cost.state == "current" for c in offered)
    assert all("bottom quarter" in (c.detail or "") or "whole" in (c.detail or "")
               for c in offered)


def test_the_jobs_that_work_on_the_current_engines(link, media, tmp_path):
    """Three of the five, against the engines as they are at cb1c290.

    The other two are engine defects, named in the next test rather than waved
    through here: a test that accepts "ok or failed" for a job is a test that
    cannot fail.
    """

    from engine_link.runner import jobs_for, run_jobs

    records = run_jobs(link, jobs_for(media), str(tmp_path / "out"), link.brand,
                       echo=lambda *a, **k: None)
    by_name = {record["name"]: record for record in records}
    for name in ("image read", "PDF read", "dub"):
        record = by_name[name]
        assert record["routed"], record.get("sentence")
        assert record["outcome"]["status"] == "ok", (name, record["outcome"]["errors"])
        assert record["outcome"]["conforming"] is True, (name,
                                                         record["outcome"]["conformance"])
        if name != "dub":
            # A dub's audio is media the layer cannot parse, so `verified` is
            # false for it by design and the record says which files it checked.
            assert record["verified"], name
    dub = by_name["dub"]
    by_kind = {}
    for row in dub["outcome"]["outputs"]:
        by_kind.setdefault(row["kind"], set()).add(row["verification"])
    assert by_kind["subtitles"] == {"layer"}
    assert by_kind["audio"] == {"engine_only"}, "media the layer cannot parse says so"


def test_the_video_read_path_is_proven_with_one_worker(link, media, tmp_path):
    """A tripwire for the layer's video path, not for the engine's race.

    The race is in the engine's parallel frame reads; pinning one worker removes
    it by construction, so this asserts one outcome: ok, with every output the
    layer checked itself. It covers the video path, the frame-region plumbing and
    the output checks.
    """

    if "video" not in media:
        pytest.skip("no sample clip on this machine")
    plan = link.route(Request("read", {"video": media["video"]},
                              {"workers": 1},
                              output_base=str(tmp_path / "video-one")))
    outcome = link.run(plan)
    assert outcome.status == "ok", outcome.errors
    assert outcome.outputs
    assert all(row.verification == "layer" for row in outcome.outputs)
    assert plan.options["workers"] == 1


def test_the_media_conversion_defect_is_named(link, media, tmp_path):
    """The two jobs that fail, and why, so a fix on the engine side shows up here.

    Both are engine defects, not layer ones. When they are fixed this test fails
    and should become an all-five-ok assertion:

    - video read: the OCR engine raises FileNotFoundError on a frame it wrote
      itself (`ocr-video-*/window-0000000/frame_000008.png`), with two workers
      reading the clip;
    - media conversion: the formats engine returns an output of kind `video`
      while its manifest still declares `media`, so the layer's declared-kind
      check refuses it — the engine's output moved to contract 1.2 and its
      manifest did not.
    """

    from engine_link.runner import jobs_for, run_jobs

    records = run_jobs(link, jobs_for(media), str(tmp_path / "out2"), link.brand,
                       echo=lambda *a, **k: None)
    by_name = {record["name"]: record for record in records}

    convert = by_name["media conversion"]["outcome"]
    assert convert["status"] == "failed"
    assert convert["errors"][0]["code"] == "output_kind_unknown"
    assert "declares ['media', 'report']" in convert["errors"][0]["detail"]

    # The video read is not asserted here: the engine's race makes it ok on one
    # run and a FileNotFoundError on the next, and a test that accepts either
    # outcome cannot fail. The race is named in ENGINE-NOTES instead of being
    # dressed up as a tripwire.
