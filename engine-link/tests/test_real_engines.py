"""The layer against the three real engine packages, end to end.

Skipped when the packages are not on this machine. They are not shipped with the
layer: they are their own archives, and this file is what proves the layer works
against them rather than against stubs.
"""

from __future__ import annotations

import json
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
    """The three ids are the contract fact; the kinds are read from the packages.

    `id` is the stable handle and the only thing a consumer may key on, so the
    three ids are asserted. `kind` is a free string for a person and is not an
    enum, so it is not asserted here: each handle's kind has to be the one its
    own manifest declares, which is the property the layer can be held to on any
    package version.
    """

    assert {handle.engine_id for handle in link.handles} == {"ocr", "tts",
                                                            "formats-engine"}
    for handle in link.handles:
        with open(os.path.join(handle.directory, "manifest.json"),
                  encoding="utf-8") as opened:
            document = json.load(opened)
        assert handle.kind == document.get("kind"), handle.engine_id
    assert link.failures == []


def test_every_package_now_ships_a_manifest_file(link):
    """OCR used to generate its manifest in code and ship no file; it ships one now.

    What is asserted is what a package can be held to on any machine: a
    manifest.json is there, it parses, and the layer read it. Where the layer
    came back with the engine's own answer instead (`manifest_source ==
    "engine"`), the two documents disagreed, and that is a fact about the
    package rather than a failure of the layer - formats-engine's shipped file
    counts its formats from the toolchain it was built against, so it can
    legitimately disagree with the same engine on another machine. The test then
    holds the layer to saying so: a disagreement has to arrive with a note that
    names the fields that differed, because a silent one would let a real
    mismatch through unremarked.

    The no-file discovery path is still covered, by the stub package with
    `manifest="none"`, because the loader has to keep working for a package that
    has no file to read.
    """

    for handle in link.handles:
        manifest = os.path.join(handle.directory, "manifest.json")
        assert os.path.exists(manifest), handle.engine_id
        with open(manifest, encoding="utf-8") as opened:
            document = json.load(opened)
        assert isinstance(document, dict) and document, handle.engine_id
        assert handle.info.manifest_source in ("file", "engine"), handle.engine_id
        if handle.info.manifest_disagreements:
            noted = [note for note in handle.notes if "disagree" in note]
            assert noted, f"{handle.engine_id} disagreed without saying so"
            assert handle.info.manifest_disagreements[0] in noted[0], noted[0]
        if handle.info.manifest_source == "engine":
            # The runtime answer was used, so something differed: either a
            # contract field, which is named, or the format snapshot, which is
            # expected. A source of "engine" with neither would be unexplained.
            assert (handle.info.manifest_disagreements
                    or handle.info.manifest_snapshot_differences), handle.engine_id
    assert link.handle("ocr").info.contract_version == "1.3"


def test_every_engine_declares_a_kind_a_person_can_read(link):
    """A non-empty string, and nothing more is claimed about it.

    The three packages say "reader", "tts" and "formats"; the layer does not
    treat those as a list, and no routing decision reads the field.
    """

    for handle in link.handles:
        assert isinstance(handle.info.kind, str) and handle.info.kind.strip(), \
            handle.engine_id


def test_each_engine_answers_the_capability_question(link):
    """Every answer the capability gives is one the manifest asked for.

    The operation ids are read from each package's own manifest rather than
    written here: a list of ids in a test is a snapshot of one machine's
    packages pretending to be a contract, and it fails on a package that added
    an operation for a good reason.
    """

    for handle in link.handles:
        capability = link.capability(handle.engine_id)
        declared = {row.id for row in handle.info.operations}
        assert {row.id for row in capability.operations} == declared, handle.engine_id
        for row in capability.operations:
            # Available, or unavailable with the reason it says so: what a
            # machine lacks is a fact about the machine, and the layer's job is
            # to report it rather than to hide it.
            #
            # This assertion can be red for a reason that is not the layer. An
            # engine whose contract version predates the capability `reason`
            # field can report an operation unavailable and have nothing to say
            # about why - formats-engine r26 does exactly that - and then this
            # line fires on a correct layer. It went green on r27 without the
            # test changing. If it is red, read the engine's version before
            # reading the layer's code.
            assert row.available or row.reason, (handle.engine_id, row.id)
        assert capability.costs, handle.engine_id
        assert all(cost.unit.raw for cost in capability.costs), handle.engine_id
        if handle.info.languages is not None:
            assert len(capability.languages or []) == len(handle.info.languages), \
                handle.engine_id


def test_every_cost_is_either_current_with_samples_or_unknown_with_a_reason(link):
    """The rule, on every engine, rather than one machine's audit state.

    It used to be written as "the formats engine's costs are current because the
    audit has run three passes", which was a fact about the machine that ran the
    audit. On a machine that has not measured, the same package legitimately
    reports unknown, and the layer must say why either way.
    """

    for handle in link.handles:
        capability = link.capability(handle.engine_id)
        for cost in capability.costs:
            if cost.state == "current":
                assert cost.samples and cost.needed and cost.samples >= cost.needed, \
                    (handle.engine_id, cost.unit.raw)
            else:
                assert cost.reason, (handle.engine_id, cost.unit.raw)


def test_the_ocr_engine_offers_the_frame_regions_its_manifest_declares(link):
    """The regions, and the sentences, are the manifest's, not a snapshot of it."""

    from engine_link import choices as choices_module

    handle = link.handle("ocr")
    declared = next((row for row in handle.info.raw.get("options") or []
                     if row.get("id") == "frame_region"), None)
    offered = [c for c in choices_module.choices(handle, "read", brand=link.brand)
               if c.dimension == "frame_region"]
    assert offered, "the manifest declares frame regions and none were offered"
    if declared and declared.get("values"):
        assert {c.value for c in offered} == {row.get("id")
                                              for row in declared["values"]}
        by_value = {row.get("id"): row for row in declared["values"]}
        for choice in offered:
            purpose = by_value[choice.value].get("purpose")
            if purpose:
                assert purpose in (choice.detail or ""), choice.value


def test_the_jobs_that_work_on_the_current_engines(link, media, tmp_path):
    """Three of the five, against whichever packages are installed.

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


def test_a_kind_the_manifest_does_not_declare_is_refused_and_named(link, media,
                                                                  tmp_path):
    """An undeclared output kind is refused, and the refusal says which.

    This used to assert the formats engine's 1.3.2 shape - an output of kind
    `video` against a manifest declaring `['media', 'report']` - which was a
    snapshot of one package version rather than a rule. A current package
    derives its `produces` from its audit rows, so the literal was going to fail
    for a reason that is not the layer. The property asserted here holds on any
    version, and it fails if either half of it is wrong: an undeclared kind is
    refused, a declared one is not.
    """

    from engine_link.runner import jobs_for, run_jobs

    records = run_jobs(link, jobs_for(media), str(tmp_path / "out2"), link.brand,
                       echo=lambda *a, **k: None)
    by_name = {record["name"]: record for record in records}
    convert = by_name["media conversion"]["outcome"]
    declared = set(link.handle("formats-engine").info.produced_kinds())
    returned = {row["kind"] for row in convert["outputs"] if row.get("kind")}
    refusals = [row for row in convert["errors"]
                if row["code"] == "output_kind_unknown"]

    undeclared = returned - declared
    if undeclared:
        assert refusals, f"{sorted(undeclared)} came back and nothing refused them"
        assert any(kind in refusals[0]["detail"] for kind in undeclared), refusals[0]
    else:
        assert not refusals, (refusals, sorted(declared))

    # The video read is not asserted here: the engine's frame race makes it ok on
    # one run and a FileNotFoundError on the next, and a test that accepts either
    # outcome cannot fail. The race is named in ENGINE-NOTES instead of being
    # dressed up as a tripwire.
