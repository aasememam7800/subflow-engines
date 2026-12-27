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
    # A live answer that was refused by name is not an answer: the engine is saying it
    # cannot tell live from a snapshot here, which is exactly when a dub test must not
    # claim the service works. Only a live answer that came back live counts.
    if capability.live is not True:
        return False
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
        # The version the layer reports is the version the package declares, not the
        # newest one the layer knows. Read from the package: a literal here would be
        # one machine's package pretending to be a contract, and it was one: this
        # line said "1.3" for a package that had moved to 1.4, and nothing noticed
        # because the real-engine suite only runs when engines are configured.
        declared = document.get("contract_version")
        assert declared, handle.engine_id
        assert handle.info.contract_version == declared, (handle.engine_id,
                                                          handle.info.contract_version,
                                                          declared)


def test_every_engine_declares_a_kind_a_person_can_read(link):
    """A non-empty string, and nothing more is claimed about it.

    The three packages say "reader", "tts" and "formats"; the layer does not
    treat those as a list, and no routing decision reads the field.
    """

    for handle in link.handles:
        assert isinstance(handle.info.kind, str) and handle.info.kind.strip(), \
            handle.engine_id


def _cost_row_rule_failures(capability):
    """What is wrong with the cost rows, as sentences rather than one assertion.

    The rule comes from the builder's own statement of the shape: one row per declared
    pair, not one per build; a row that claims a measurement carries a unit and its
    sample count; a row that does not must carry no number and must say why. Written as
    a function so a stub can drive it: on this machine every real row is measured, and a
    rule that only ever sees measured rows cannot show that it rejects a row claiming a
    measurement it does not have.
    """

    problems = []
    for cost in capability.costs:
        where = (cost.operation, cost.format, cost.intent)
        if not cost.operation:
            problems.append(f"a cost row names no operation: {where}")
        if cost.usable:
            if not cost.unit.raw or not cost.samples:
                problems.append(f"a row claims a measurement and carries no unit or no "
                                f"sample count: {where}")
        else:
            if cost.unit.value_ms is not None:
                problems.append(f"a row that is not usable carries a number: {where}")
            if not cost.reason:
                problems.append(f"a row that is not usable gives no reason: {where}")
    return problems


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
        # One row per declared pair, not one row per build. A build whose table was
        # measured elsewhere declares every pair it can produce with cost, tolerance and
        # samples null and cost_state `not_measured_here`; a measured row carries its
        # cost and the rest stay declared. So the rule is per row: a row that claims a
        # measurement carries a unit and its sample count, and a row that does not must
        # carry no number and must say why.
        assert capability.costs, handle.engine_id
        problems = _cost_row_rule_failures(capability)
        assert not problems, (handle.engine_id, problems)
        # And the layer must not have collapsed them: every row the engine declared is
        # a row the consumer sees. A consumer that sees one row where the engine
        # declared many cannot tell a measured build from a foreign one, and after one
        # conversion an engine that stops declaring its other pairs looks identical to
        # an engine that only ever had one.
        declared_rows = len((capability.raw or {}).get("costs") or [])
        assert len(capability.costs) == declared_rows, (
            f"{handle.engine_id}: the engine declared {declared_rows} cost rows and the "
            f"layer kept {len(capability.costs)}")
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


def _files_the_declaration_does_not_cover(directory, declared, files):
    """Files the package arrived with that no declared path covers.

    `files` is the package's own list, taken when the layer loaded it - not the
    directory as it stands now. Three times in one day a checking tool reported its own
    footprint as a defect in the package it was measuring: a coverage check that walked
    the live tree after other tools had run would have been the fourth.

    Nothing is exempt. The one name that used to be exempt was pytest's cache
    directory, which made a package that shipped anything under it invisible to both
    this check and the fingerprint; the harness now runs with the cache provider off,
    so the name is engine content like any other and a file under it is a finding.
    """

    from conftest import _is_covered, _shipped_files

    covered = set(_shipped_files(directory, declared))
    extra = []
    for relative in files:
        if relative in covered or not _is_covered(relative):
            continue
        extra.append(relative)
    return sorted(extra)


def test_a_build_identity_is_present_and_recomputable_or_its_absence_is_recorded(link,
                                                                                declared_digest):
    """The identity is recomputed from the declaration, and the declaration covers
    what the package ships.

    Two claims, checked separately because they have different subjects. The digest
    is arithmetic over the declared set, and it is compared to the declared build.
    The coverage claim is about the files the package arrived with, and nothing in
    that list is exempt: `.cache` was never exempt, and pytest's cache directory is
    not either, since the harness no longer writes one.
    """

    from conftest import declared_shipped_paths

    for handle in link.handles:
        info = handle.info
        if info.contract_version == "1.4":
            assert info.build, f"{handle.engine_id} declares 1.4 and carries no build"
        if info.build is None:
            assert info.contract_version != "1.4", handle.engine_id
            assert info.cache_key is None, "a version must never stand in for a build"
            # the note is written where the manifest was read, which is the info
            assert any("no build" in note for note in info.notes), info.notes
            continue
        assert info.build_problem is None, info.build_problem
        assert info.build.startswith(info.version + "+"), (info.build, info.version)
        with open(os.path.join(handle.directory, "manifest.json"),
                  encoding="utf-8") as opened:
            shipped = declared_shipped_paths(json.load(opened))
        assert shipped, (f"{handle.engine_id} declares a build and no shipped_paths, "
                         f"so the value it carries cannot be recomputed by anyone")
        recomputed = declared_digest(handle.directory, shipped)
        assert info.build.split("+", 1)[1] == recomputed, (
            f"{handle.engine_id} declares {info.build} and its shipped files hash to "
            f"{recomputed}")
        extra = _files_the_declaration_does_not_cover(handle.directory, shipped,
                                                      handle.files_at_load)
        assert not extra, (f"{handle.engine_id}: {extra} arrived with the package and "
                           f"no declared path covers them")


# The fleet's identity functions, by name. The contract says a package carries a
# build identity; it does not say what the function is called, so this table is a
# snapshot of the three packages and a fourth engine has to be added here.
IDENTITY_FUNCTIONS = {
    "ocr": ("ocr_engine.docs", "build_id"),
    "tts": ("tts_engine.contract", "build_identity"),
    "formats-engine": ("formats_engine.contract", "tree_build"),
}


def test_an_engines_identity_reads_the_declaration_and_not_the_directory(link, tmp_path,
                                                                        declared_digest):
    """The identity is a function of the declaration, and which questions can be
    asked depends on the shape of the declaration.

    On a clean tree "read the declaration" and "walk the directory" are the same
    function, which is how a tree-walking identity survived a signature, a three-number
    table and an independent recompute: every one of those ran on a clean tree.

    A declaration has two shapes, and asking a question of the wrong shape produces a
    false failure, so each question names the shape it applies to.

    Every declaration, whatever its shape:

    - A file outside every declared path must not enter. This is what makes the value
      a consumer can trust, and it is where a tree walk gives itself away. For a
      file-only declaration that includes a `.pyc` beside the declared files: it is
      undeclared, so it cannot enter.

    A declaration that names a directory, because a declared directory means its
    subtree and nothing else:

    - A file inside a declared directory must enter. An identity that ignores one is
      not reading the declaration, it is reading a fixed list of files it happens to
      know.
    - A `.pyc` inside a declared directory is a file like any other. Python only writes
      bytecode into `__pycache__`, so a suffix rule records a build that covers less
      than the package ships.
    - The control for that one: `__pycache__` inside a declared directory must not
      enter. Without the control, "a `.pyc` counts" would pass a build that counts
      everything, including the bytecode the import just wrote.

    A file-only declaration cannot be asked the subtree questions: nothing in it can
    name a directory, so there is no subtree for a file to be inside of. The check says
    so rather than skipping silently, because a check that quietly has nothing to do is
    the defect this suite keeps finding.

    Each engine's value is also compared against this suite's recompute over the same
    declaration, written from the contract's rule and not from the engine's code, so
    "moved" and "moved the same way" are both checked. Run on a copy: the packages
    under test are the ones that were signed.
    """

    import importlib
    import shutil

    from conftest import shipped_set_defects

    def hex_part(value):
        # A build identity is `<version>+<12 hex>`; the digest is the part that
        # answers this question. OCR's own function returns the hex alone.
        return str(value).split("+")[-1]

    failures = []
    asked = {"root": 0, "subtree": 0}
    for handle in link.handles:
        module_name, function_name = IDENTITY_FUNCTIONS[handle.engine_id]
        function = getattr(importlib.import_module(module_name), function_name)
        copy = tmp_path / handle.engine_id
        shutil.copytree(handle.directory, copy)
        declared = list(handle.info.shipped_paths or ())
        if not declared:
            failures.append(f"{handle.engine_id}: no declaration to read")
            continue
        clean = function(str(copy))
        if hex_part(clean) != declared_digest(str(copy), declared):
            failures.append(f"{handle.engine_id}: {clean} is not what the declaration "
                            f"says ({declared_digest(str(copy), declared)})")
        declared_dirs = [entry for entry in declared if (copy / entry).is_dir()]

        # Every declaration: what nobody declared cannot enter.
        asked["root"] += 1
        for name in ("not-declared.txt", "not-declared.cpython-310.pyc"):
            (copy / name).write_text("a file nobody declared\n")
            if hex_part(function(str(copy))) != hex_part(clean):
                failures.append(f"{handle.engine_id}: {clean} became {function(str(copy))} "
                                f"when an undeclared {name!r} was added at the root")
            # The other half of the same rule: a file the identity refuses to enter must
            # be reported, not quietly ignored. A build that does not enter it and a
            # checker that does not name it would leave the file invisible twice.
            if not any(name in defect for defect in shipped_set_defects(str(copy), declared)):
                failures.append(f"{handle.engine_id}: an undeclared {name!r} at the root "
                                f"did not enter the identity and was not reported either")
            (copy / name).unlink()

        if not declared_dirs:
            # Nothing in this declaration can name a directory, so there is no
            # subtree to plant into and the two subtree questions do not apply.
            continue

        for name, what in (("declared-stray.txt", "a file"),
                           ("declared-stray.cpython-310.pyc", "a .pyc")):
            target = copy / declared_dirs[0] / name
            target.write_text("a file the declaration covers\n")
            moved = function(str(copy))
            mine = declared_digest(str(copy), declared)
            if hex_part(moved) == hex_part(clean):
                failures.append(f"{handle.engine_id}: {what} added inside the declared "
                                f"directory {declared_dirs[0]!r} did not enter the "
                                f"identity, which stayed {clean}")
            elif hex_part(moved) != mine:
                failures.append(f"{handle.engine_id}: {what} inside {declared_dirs[0]!r} "
                                f"gave {moved} and the declaration says {mine}")
            # And the other half: a file the declaration covers is not reported as
            # undeclared. The two placements have opposite correct answers and a check
            # that tests one of them proves nothing about the other.
            if any(name in defect for defect in shipped_set_defects(str(copy), declared)):
                failures.append(f"{handle.engine_id}: {what} inside the declared "
                                f"directory {declared_dirs[0]!r} was reported undeclared, "
                                f"but the declaration covers that subtree")
            target.unlink()

        asked["subtree"] += 1
        # The control: bytecode the import wrote is not content.
        pycache = copy / declared_dirs[0] / "__pycache__"
        pycache.mkdir()
        (pycache / "declared-stray.cpython-310.pyc").write_text("bytecode\n")
        if hex_part(function(str(copy))) != hex_part(clean):
            failures.append(f"{handle.engine_id}: {clean} became {function(str(copy))} "
                            f"when __pycache__ was created inside "
                            f"{declared_dirs[0]!r}, so the build counts the bytecode "
                            f"the import wrote")
        shutil.rmtree(pycache)
    # The check has to have had something to do. If every package in the set declared
    # files only, the two subtree questions would pass by never being asked, which is
    # the failure this suite keeps finding in other instruments.
    assert asked["root"] == len(link.handles), asked
    assert asked["subtree"] > 0, ("no package in this set declares a directory, so the "
                                  "subtree questions were never asked")
    assert not failures, "\n".join(failures)


def test_the_coverage_check_judges_what_arrived_and_not_what_a_tool_left_behind(
        link, stub_dir, state_root):
    """A file written into a package after it was loaded is not the package's.

    This check reported a tool's own scratch file as an undeclared file in a signed
    package. The list it reads is the one taken at load, so anything written later -
    by the harness, by a probe, by another test - cannot be reported. A file that was
    there when the package arrived still is, and so is one under a name the exception
    does not cover.
    """

    from conftest import make_engine
    from engine_link.loader import load as load_package

    directory = make_engine(stub_dir, "arrived")
    handle = load_package(directory, state_root)
    arrived = handle.files_at_load
    assert "manifest.json" in arrived or "spec.json" in arrived, arrived

    # A tool's scratch file, written after the load: not in the snapshot.
    scratch = os.path.join(directory, "reports")
    os.makedirs(scratch, exist_ok=True)
    with open(os.path.join(scratch, "absence_probe.json"), "w", encoding="utf-8") as f:
        f.write("{}\n")
    assert not any("absence_probe" in name for name in arrived), arrived


def test_a_package_that_ships_under_the_harness_cache_name_is_still_a_finding(
        stub_dir, state_root):
    """The name pytest uses for its cache is engine content like any other.

    It used to be the one name both this check and the layer's fingerprint skipped, so
    a package that shipped anything under `.pytest_cache` was invisible to the two
    checks that could see it: the coverage check reported nothing for it, and adding a
    second file under it did not move the fingerprint. The exception is removed rather
    than narrowed - the harness runs pytest with the cache provider off, so nothing
    writes that directory into a package, and the name needs no exemption. This test
    plants the files instead of describing the exception, because a test of an
    exception's shape is not a test of its safety.
    """

    from conftest import make_engine
    from engine_link import loader
    from engine_link.loader import load as load_package

    directory = make_engine(stub_dir, "cachepkg")
    planted = os.path.join(directory, ".pytest_cache")
    os.makedirs(planted, exist_ok=True)
    with open(os.path.join(planted, "payload.py"), "w", encoding="utf-8") as opened:
        opened.write("# shipped under the harness's cache name, declared nowhere\n")

    handle = load_package(directory, state_root)
    assert ".pytest_cache/payload.py" in handle.files_at_load, handle.files_at_load
    extra = _files_the_declaration_does_not_cover(directory, ["spec.json"],
                                                  handle.files_at_load)
    assert ".pytest_cache/payload.py" in extra, extra

    before = loader.fingerprint(directory)
    with open(os.path.join(planted, "second.py"), "w", encoding="utf-8") as opened:
        opened.write("# a second file under the same name\n")
    assert loader.fingerprint(directory) != before, (
        "a package that changed under .pytest_cache must not read as unchanged")
    assert ".pytest_cache" not in loader.IGNORED_NAMES, sorted(loader.IGNORED_NAMES)


def test_the_harness_writes_no_cache_into_the_package_it_judges():
    """pytest's cache provider is off, so this run cannot litter the tree.

    The checkout is a package this suite loads, so a `.pytest_cache` at the root would
    be a file the package "arrived" with on the next load - the same self-reporting
    footprint in a different directory.

    This detects a leftover, not a same-run write, and that is as early as a check of
    this kind can see it: pytest creates the directory during the session rather than
    before it, so with `addopts` removed the first run passes and leaves the directory
    behind, and the second run fails. Measured both ways. Do not "fix" this by moving
    the check earlier: while the tests run, the directory does not exist.
    """

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert not os.path.exists(os.path.join(root, ".pytest_cache")), (
        "pytest wrote its cache into the package under test: -p no:cacheprovider in "
        "pytest.ini is what keeps it out, and nothing exempts the name any more")


def test_the_cost_row_rule_rejects_a_measurement_it_does_not_have(stub_dir, state_root):
    """The rule, driven by documents rather than by whatever this machine measured.

    Every real row on a machine that has run the audit is measured, so the rule's other
    half - a row that claims a measurement it does not carry, or carries a number while
    saying it is not usable - can only be shown with a document built to break it.
    """

    import copy

    from conftest import DEFAULT_COST, make_engine
    from engine_link.loader import load as load_package

    def failures_for(cost_row):
        directory = make_engine(stub_dir, f"row{abs(hash(str(cost_row))) % 10000}",
                                costs=[cost_row])
        return _cost_row_rule_failures(load_package(directory, state_root).capability())

    declared = copy.deepcopy(DEFAULT_COST)
    declared["cost"] = None
    declared["tolerance"] = None
    declared["samples"] = None
    declared["cost_state"] = "not_measured_here"
    declared["usable"] = False
    declared["note"] = "the shipped table was measured elsewhere"
    assert failures_for(declared) == []

    # A row that calls itself current and carries no number is not a measurement the
    # layer will route on: it is downgraded to unknown with the engine as the reason,
    # which is the layer refusing to trust a claim rather than the rule catching it.
    claims = copy.deepcopy(DEFAULT_COST)
    claims["cost"] = None
    directory = make_engine(stub_dir, "claims", costs=[claims])
    capability = load_package(directory, state_root).capability()
    assert not capability.costs[0].usable, capability.costs[0]
    assert capability.costs[0].reason == "none", capability.costs[0]

    numbered = copy.deepcopy(declared)            # not usable, but carries a number
    numbered["cost"] = {"value": 12.0, "unit": "ms", "basis": "measured",
                        "expires_at": "2027-03-26"}
    assert failures_for(numbered), "a row that is not usable must carry no number"
