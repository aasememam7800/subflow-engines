"""Nothing the engine does writes beside its own code.

Found by running the gate against a fresh extraction instead of a working tree:
the first live voice-catalogue fetch created tts_engine/.cache/edge_voices.json
inside the package. The gate's c08 asks what a run ADDED, so on a machine where
the file already existed every run passed. With the package directory read-only,
as a wheel in site-packages or a read-only code mount has it, list_voices()
raised PermissionError and a normal deployment could not list voices at all.

These tests are written to fail on that build and pass on this one.
"""
import asyncio
import io
import os
import shutil
import subprocess
import sys

import pytest

from tts_engine import contract
from tts_engine.dub import DubOptions, dub_file
from tts_engine.providers import edge as edge_module
from tts_engine.providers.edge import EdgeProvider, cache_dir_beside_state
from tts_engine.providers.tone import ToneProvider
from tts_engine.verify import verify_dir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "tts_engine")

FAKE_VOICES = [
    {"ShortName": "ar-EG-SalmaNeural", "Locale": "ar-EG", "Gender": "Female",
     "FriendlyName": "Microsoft Salma Multilingual"},
    {"ShortName": "en-US-AriaNeural", "Locale": "en-US", "Gender": "Female",
     "FriendlyName": "Microsoft Aria Online"},
]


@pytest.fixture
def fake_service(monkeypatch):
    """The voice list without the network."""
    calls = {"n": 0}

    async def list_voices():
        calls["n"] += 1
        return FAKE_VOICES

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", list_voices)
    return calls


def package_files():
    found = set()
    for base, dirs, names in os.walk(PACKAGE):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            found.add(os.path.relpath(os.path.join(base, name), PACKAGE))
    return found


def read_only_copy(tmp_path):
    """A copy of the package in a directory that can be made read-only.

    chmod does not stick on the project directory in this environment, so the
    read-only case is built where it does: a copy under the temporary directory,
    with its mode bits cleared, driven in a subprocess so nothing already
    imported can hide the failure.
    """
    root = tmp_path / "install"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(
        "__pycache__", ".pytest_cache", "out", ".git", ".cache"))
    for base, dirs, _ in os.walk(root / "tts_engine"):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        os.chmod(base, 0o555)
    os.chmod(root / "tts_engine", 0o555)
    if os.access(str(root / "tts_engine"), os.W_OK):
        pytest.skip("this filesystem does not honour a read-only directory")
    return root


def run_in(root, code, tmp_path, extra_env=None):
    env = dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1")
    env.update(extra_env or {})
    return subprocess.run([sys.executable, "-c", code], cwd=str(root), env=env,
                          capture_output=True, text=True)


def test_the_cache_location_is_inside_the_state_directory(tmp_path):
    state = str(tmp_path / "state" / "engine-state.json")
    cache = cache_dir_beside_state(state)
    assert cache == os.path.join(str(tmp_path / "state"), "voice-cache")
    assert PACKAGE not in os.path.abspath(cache)
    assert cache_dir_beside_state("") == ""


def test_listing_voices_writes_nothing_beside_the_code(fake_service):
    before = package_files()
    voices = asyncio.run(EdgeProvider().list_voices())
    assert [v.short_name for v in voices] == ["ar-EG-SalmaNeural", "en-US-AriaNeural"]
    assert package_files() == before, "listing voices added a file to the package"


def test_listing_voices_works_with_the_package_directory_read_only(tmp_path):
    root = read_only_copy(tmp_path)
    code = """
import asyncio, sys
import edge_tts
async def fake():
    return [{"ShortName": "ar-EG-SalmaNeural", "Locale": "ar-EG", "Gender": "Female",
             "FriendlyName": "Salma"}]
edge_tts.list_voices = fake
from tts_engine.providers.edge import EdgeProvider
voices = asyncio.run(EdgeProvider().list_voices())
print("VOICES", len(voices), voices[0].short_name)
"""
    done = run_in(root, code, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "VOICES 1 ar-EG-SalmaNeural" in done.stdout


def test_the_whole_dub_path_runs_with_the_package_directory_read_only(tmp_path):
    """The test that would have caught the read-only case without being told where.

    The whole CLI path, from reading subtitles to encoding audio and verifying
    it, against an install the engine cannot write to.
    """
    root = read_only_copy(tmp_path)
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,500\nhello there, this is a test.\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "tts_engine", "dub", "--srt", str(src),
         "--provider", "tone", "--voice", "tone-en", "--out", str(out), "--verify"],
        cwd=str(root), capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1"))
    assert done.returncode == 0, done.stderr + done.stdout
    assert '"ok": true' in done.stdout
    assert not os.path.exists(os.path.join(str(root), "tts_engine", ".cache"))


def test_a_whole_dub_writes_nothing_beside_the_code(tmp_path):
    """The portable half of the read-only pair: nothing is added to the package.

    The two tests above need a directory that really cannot be written, which needs
    chmod to stick and a filesystem that honours it - neither is true on Windows, so
    they are called not-proven there. This one asserts the property that makes the
    read-only case survivable, on any platform: a whole CLI dub, from subtitles to
    verified audio, adds no file to the package and leaves no .cache beside it.
    """
    before = package_files()
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,300 --> 00:00:02,500\nhello there, this is a test.\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "tts_engine", "dub", "--srt", str(src),
         "--provider", "tone", "--voice", "tone-en", "--out", str(out), "--verify"],
        cwd=str(ROOT), capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1"))
    assert done.returncode == 0, done.stderr + done.stdout
    assert '"ok": true' in done.stdout
    assert package_files() == before, "a whole dub added a file to the package"
    assert not os.path.exists(os.path.join(PACKAGE, ".cache"))


def test_the_engine_caches_the_catalogue_in_the_state_directory(tmp_path, fake_service):
    state = str(tmp_path / "state" / "engine-state.json")
    engine = contract.Engine(state_path=state)
    caps = engine.capabilities(live=True)
    assert caps["languages"], caps
    cache = os.path.join(str(tmp_path / "state"), "voice-cache", "edge_voices.json")
    assert os.path.exists(cache), "the catalogue was not cached in the state directory"
    assert fake_service["n"] == 1
    # live still means probed now: the cache is a fallback, not a substitute
    engine.capabilities(live=True)
    assert fake_service["n"] == 2


def test_a_cache_that_cannot_be_written_costs_a_refetch_not_a_run(tmp_path, fake_service):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("this is a file, so a cache directory cannot be made here")
    provider = EdgeProvider(cache_dir=str(blocker / "cache"))
    voices = asyncio.run(provider.list_voices())
    assert len(voices) == 2, "a failed cache write took the voice list with it"


def test_the_fallback_cache_is_read_when_the_service_is_down(tmp_path, monkeypatch,
                                                            fake_service):
    cache = tmp_path / "cache"
    provider = EdgeProvider(cache_dir=str(cache))
    asyncio.run(provider.list_voices())              # writes the cache
    assert os.path.exists(cache / "edge_voices.json")

    async def offline():
        raise OSError("no network")

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", offline)
    fresh = EdgeProvider(cache_dir=str(cache))
    voices = asyncio.run(fresh.list_voices())
    assert [v.short_name for v in voices] == ["ar-EG-SalmaNeural", "en-US-AriaNeural"]


def test_no_cache_means_no_file_anywhere(tmp_path, monkeypatch):
    """With no cache directory given, a failed fetch fails rather than inventing a file."""
    async def offline():
        raise OSError("no network")

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", offline)
    before = package_files()
    with pytest.raises(Exception):
        asyncio.run(EdgeProvider().list_voices())
    assert package_files() == before


def test_a_provider_that_raises_produces_no_usable_audio_not_provider_failed(tmp_path):
    """The row said "a provider returned audio the engine could not use".

    A provider that raises during synthesis is caught per cue inside the dub, so the run
    ends as no_usable_audio with the cue named - not as provider_failed. This asserts the
    code that actually comes out, so the two rows cannot drift back into describing one
    another.
    """
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,200 --> 00:00:01,000\nhello\n", encoding="utf-8")

    class Boom(Exception):
        pass

    class RaisingProvider(ToneProvider):
        async def synthesize(self, *args, **kwargs):
            raise Boom("the provider fell over")

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = contract.get_provider
    contract.get_provider = lambda *a, **k: RaisingProvider()
    try:
        result = engine.run({"job_id": "raising", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}]},
                             "outputs_dir": str(tmp_path / "out")})
    finally:
        contract.get_provider = original
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["no_usable_audio"], result["errors"]
    assert "nothing was published" in result["errors"][0]["detail"]


def test_an_unclassified_exception_from_the_run_body_is_a_provider_failed_result(tmp_path):
    """provider_failed is a backstop: the run body raising something it does not classify.

    The reachable path is the dub call itself, not a provider's own exception - a provider
    that raises is caught per cue and becomes no_usable_audio. What this proves is that the
    backstop exists, returns a failed result rather than raising out of run(), and names the
    exception type.
    """
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,200 --> 00:00:01,000\nhello\n", encoding="utf-8")

    class Boom(Exception):
        pass

    def explode(*args, **kwargs):
        raise Boom("unclassified")

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = contract.dub_targets
    contract.dub_targets = explode
    try:
        result = engine.run({"job_id": "unclassified", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}]},
                             "outputs_dir": str(tmp_path / "out")})
    finally:
        contract.dub_targets = original
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["provider_failed"], result["errors"]
    assert "Boom" in result["errors"][0]["detail"]


def test_a_directory_where_a_subtitle_file_belongs_is_a_run_failed_result(tmp_path):
    """run_failed is the code for an input the engine cannot read, and this is that input."""
    directory = tmp_path / "adir"
    directory.mkdir()
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "unreadable", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(directory)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["run_failed"], result["errors"]


def test_a_real_answer_carries_the_check_names_the_table_lists(tmp_path):
    """Every check name the table lists is a name a real answer carries.

    The table is the list a caller branches on; a row that no answer ever produces is a row
    that tells a caller to wait for something that never arrives. This runs the engine's own
    dub and verification on a two-cue file and asserts the names it finds.
    """
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:01,900\nhello there\n\n"
                   "2\n00:00:02,500 --> 00:00:03,900\nsecond cue\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "checks", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result
    seen = set()
    stack = [result]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "checks" and isinstance(value, list):
                    seen.update(v for v in value if isinstance(v, str))
                else:
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    for name in ("decoded", "parsed", "non_empty", "read", "json_parsed",
                 "required_keys_present", "timeline_ok", "cue_count_matches_report",
                 "samples_present", "text_matches_report",
                 "duration_matches_report_within_1ms", "duration_matches_report_within_48ms"):
        assert name in seen, (name, sorted(seen))


def test_the_run_codes_a_job_can_trigger_are_the_codes_the_table_lists(tmp_path):
    """One crafted job per reachable refusal, asserting the code and nothing looser."""
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,200 --> 00:00:01,000\nhello\n", encoding="utf-8")
    base = {"operation": "dub", "inputs": [{"kind": "subtitles", "path": str(src)}],
            "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
            "outputs_dir": str(tmp_path / "out")}

    missing = engine.run(dict(base, job_id="j-missing",
                              inputs=[{"kind": "subtitles", "path": str(tmp_path / "nope.srt")}]))
    assert [e["code"] for e in missing["errors"]] == ["input_missing"], missing

    no_language = engine.run(dict(base, job_id="j-lang", options={"provider": "tone"}))
    assert [e["code"] for e in no_language["errors"]] == ["no_language"], no_language

    unsupported = engine.run(dict(base, job_id="j-op", operation="translate"))
    assert [e["code"] for e in unsupported["errors"]] == ["unsupported_operation"], unsupported

    original = engine.check_binaries
    engine.check_binaries = lambda: ["ffmpeg is not on the path"]
    try:
        no_binary = engine.run(dict(base, job_id="j-bin"))
    finally:
        engine.check_binaries = original
    assert [e["code"] for e in no_binary["errors"]] == ["binary_missing"], no_binary


def test_a_verified_dub_directory_carries_the_timing_checks_the_table_lists(tmp_path):
    """The timing checks are names a caller sees when it verifies a dub directory.

    They are not in the run result's own report-side checks, which is why a test of the run
    alone would leave four rows of the table unproven: cue_count_matches_subtitle,
    timings_in_order, word_timings_inside_their_cue and the subtitle start tolerance.
    """
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:01,900\nhello there\n\n"
                   "2\n00:00:02,500 --> 00:00:03,900\nsecond cue\n", encoding="utf-8")
    options = DubOptions(voice="tone-en", out_dir=str(tmp_path / "out"), provider="tone",
                         allow_script_mismatch=True)
    report = asyncio.run(dub_file(str(src), options, ToneProvider()))
    verified = verify_dir(report["out_dir"])
    seen = set()
    stack = [verified]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "checks" and isinstance(value, list):
                    seen.update(v for v in value if isinstance(v, str))
                else:
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    for name in ("cue_count_matches_subtitle", "timings_in_order",
                 "word_timings_inside_their_cue", "starts_match_subtitle_within_500ms"):
        assert name in seen, (name, sorted(seen))


def test_every_row_of_the_vocabulary_is_proven_or_declared_unproven():
    """No row in the vocabulary stands on nothing, and the record says how it stands.

    records/code-coverage.json is the ONE record: every declared code has a state, a
    behavioural proof names the test that went red and the class of that proof, an
    unreachable row says what was tried, and a user-facing row that nothing pins says so in
    words. This test opens the record, checks the node id's file AND function AND body, and
    refuses a row that cites a test which does not name the literal.
    """
    import json

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "records", "code-coverage.json"), encoding="utf-8") as fh:
        record = json.load(fh)
    assert set(record) == {"_method", "_totals", "codes", "_declarations"}, sorted(record)
    # every declaration the manifest publishes has a test named here, and each one says how
    # it was proved - or, plainly, why it could not be. A declaration with no entry is a
    # claim the record does not carry.
    declarations = record["_declarations"]
    assert len(declarations) == 12, len(declarations)
    for item in declarations:
        assert item["declaration"].strip() and item["proof"].strip(), item
        path, _, function = item["test"].partition("::")
        source = io.open(os.path.join(ROOT, path), encoding="utf-8").read()
        assert ("def %s(" % function) in source, item
    codes = record["codes"]
    declared = set()
    for vocabulary in contract.CODE_VOCABULARIES.values():
        declared |= set(vocabulary)
    assert set(codes) == declared, (
        "the coverage record and the registry disagree: "
        f"missing {sorted(declared - set(codes))}, extra {sorted(set(codes) - declared)}")

    import tempfile
    engine = contract.Engine(state_path=os.path.join(tempfile.mkdtemp(), "state.json"))
    carried = set()

    def walk(node):
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            carried.add(node)

    walk(engine.capabilities(live=False))
    walk(engine.build_manifest())

    sources = {}
    for name in sorted(os.listdir(os.path.join(root, "tests"))):
        if name.endswith(".py"):
            with open(os.path.join(root, "tests", name), encoding="utf-8") as fh:
                sources["tests/" + name] = fh.read()

    def carries_literal(node_id, literal):
        """Whether the named test carries the literal as a string CONSTANT it asserts on.

        A substring test over the body would accept a mention in a comment or a docstring.
        This walks the test's syntax tree instead, skips its docstring, and includes its
        decorators - so a parametrize row and the tuple a loop feeds to `assert name in seen`
        both count, and a comment never does.
        """
        import ast as _ast

        path, _, function = node_id.partition("::")
        function = function.split("[")[0]
        text = sources.get(path)
        if text is None:
            return None
        tree = _ast.parse(text)
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.FunctionDef) or node.name != function:
                continue
            docstring = None
            if node.body and isinstance(node.body[0], _ast.Expr) \
                    and isinstance(node.body[0].value, _ast.Constant):
                docstring = node.body[0].value
            for piece in list(node.decorator_list) + list(_ast.walk(node)):
                if isinstance(piece, _ast.Constant) and isinstance(piece.value, str) \
                        and piece is not docstring and piece.value == literal:
                    return True
            return False
        return None

    totals = record["_totals"]
    # Every number in the block is a count of the rows it names. Checking only
    # behavioural == count and circumstance + emission == behavioural leaves a row moved
    # between classes reading 22/20 over rows that are 21/21.
    assert totals["behavioural"] == sum(1 for v in codes.values()
                                        if v["state"] == "behavioural"), totals
    assert totals["circumstance"] == sum(1 for v in codes.values()
                                         if v.get("proof") == "circumstance"), totals
    assert totals["emission"] == sum(1 for v in codes.values()
                                     if v.get("proof") == "emission"), totals
    assert totals["reachable-unproven"] == sum(1 for v in codes.values()
                                               if v["state"] == "reachable-unproven"), totals
    assert totals["unreachable"] == sum(1 for v in codes.values()
                                        if v["state"] == "unreachable"), totals
    assert totals["circumstance"] + totals["emission"] == totals["behavioural"], totals

    for code, entry in sorted(codes.items()):
        state = entry["state"]
        detail = entry["detail"]
        assert detail.strip(), code
        if state == "behavioural":
            assert entry.get("proof") in ("circumstance", "emission"), (code, entry)
            if entry["proof"] == "emission":
                # "proven by a test that shows the name is emitted" is a true sentence, and
                # "proven" is not. The row carries the distinction, not the reader.
                assert "does not prove the circumstance" in entry.get("proof_note", ""), code
            assert "FAILED tests/" in detail, (code, detail)
            node = detail.split("FAILED ", 1)[1].split(" ")[0]
            # Both classes have to name a test that carries the literal: an emission row
            # citing any existing test would otherwise pass, which is the same hole one
            # class over.
            assert carries_literal(node, code) is True, (
                "the row for %r cites %s, and that test does not carry the literal"
                % (code, node))
        elif state == "answer":
            assert code in carried, (
                "the row for %r says an answer carries it, and none does" % code)
        elif state in ("reachable-unproven", "unreachable"):
            assert len(detail) > 20, (code, detail)
            if state == "reachable-unproven" and "user_facing" not in entry:
                # An annotation says where it is visible, in the record that ships.
                assert len(entry.get("annotation", "")) > 20, (
                    "the row for %r is neither proven, unreachable, user-facing nor an "
                    "annotation" % code)
            if state == "unreachable":
                assert detail.startswith("tried: "), (
                    "an unreachable row has to say what was tried, not only that it failed")
        else:
            raise AssertionError("unknown state %r for %r" % (state, code))
        if "user_facing" in entry:
            assert (entry.get("proof") == "circumstance" or state == "unreachable"
                    or len(entry["user_facing"]) > 20), (code, entry)


def _ffmpeg(*args):
    done = subprocess.run(["ffmpeg", "-loglevel", "error", "-y"] + list(args),
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-400:]
    return done


def _video_fixtures(tmp_path):
    """Generated here, with the pinned ffmpeg, so a fixture cannot drift from the binary."""
    good = str(tmp_path / "good.mp4")
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=160x120:d=6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-shortest",
            "-c:v", "libx264", "-c:a", "aac", good)
    loud = str(tmp_path / "loud.mp4")
    _ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=160x120:d=6",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=6", "-shortest",
            "-c:v", "libx264", "-c:a", "aac", loud)
    tiny = str(tmp_path / "tiny.mp4")
    _ffmpeg("-f", "lavfi", "-i", "color=c=red:s=160x120:d=0.4", "-c:v", "libx264", tiny)
    garbage = tmp_path / "garbage.mp4"
    garbage.write_bytes(bytes(range(256)) * 16)
    return good, loud, tiny, str(garbage)


def _mux_job(tmp_path, video, **options):
    src = tmp_path / "in.srt"
    if not src.exists():
        src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n\n"
                       "2\n00:00:02,500 --> 00:00:04,000\nsecond cue\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    opts = {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}],
            "video": video}
    opts.update(options)
    return engine.run({"job_id": "mux", "operation": "dub",
                       "inputs": [{"kind": "subtitles", "path": str(src)},
                                  {"kind": "video", "path": video}],
                       "options": opts, "outputs_dir": str(tmp_path / "out")})


def test_the_video_fixtures_produce_the_video_codes_the_table_lists(tmp_path):
    """The mux-and-verify path, run: one fixture per code, each asserted by name.

    These fixtures are generated at test time with the ffmpeg the engine pins, so nothing
    binary is checked in and a fixture cannot drift from the binary that reads it.
    """
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not on the path")
    good, loud, tiny, garbage = _video_fixtures(tmp_path)

    matched = _mux_job(tmp_path, good)
    assert matched["status"] == "ok", matched
    video = [o for o in matched["outputs"] if o["kind"] == "video"]
    assert video, [o["kind"] for o in matched["outputs"]]
    verified = verify_dir(os.path.dirname(video[0]["path"]))
    seen = set()
    stack = [verified]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "checks" and isinstance(value, list):
                    seen.update(v for v in value if isinstance(v, str))
                else:
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    assert "audio_track_matches_dub" in seen, sorted(seen)

    mismatched = _mux_job(tmp_path, loud, mux_mode="mix")
    assert [e["code"] for e in mismatched["errors"]] == ["video_audio_mismatch"], mismatched

    unreadable = _mux_job(tmp_path, garbage)
    assert [e["code"] for e in unreadable["errors"]] == ["video_unreadable"], unreadable

    too_short = _mux_job(tmp_path, tiny)
    assert [e["code"] for e in too_short["errors"]] == ["video_too_short"], too_short


def test_two_processes_in_one_output_directory_produce_output_busy(tmp_path):
    """Real contention, not a patched exception: another process holds the run's lock."""
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    first = engine.run({"job_id": "first", "operation": "dub",
                        "inputs": [{"kind": "subtitles", "path": str(src)}],
                        "options": {"provider": "tone",
                                    "languages": [{"tag": "en", "voice": "tone-en"}]},
                        "outputs_dir": str(tmp_path / "out")})
    assert first["status"] == "ok", first
    locked = os.path.dirname([o for o in first["outputs"] if o["kind"] == "audio"][0]["path"])

    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sys, time\n"
         "from tts_engine.dub import output_lock\n"
         "with output_lock(sys.argv[1]):\n"
         "    print('ready', flush=True)\n"
         "    time.sleep(30)\n", locked],
        cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "ready"
        second = engine.run({"job_id": "second", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}]},
                             "outputs_dir": str(tmp_path / "out")})
        assert [e["code"] for e in second["errors"]] == ["output_busy"], second
        assert "in use by another run" in second["errors"][0]["detail"]
    finally:
        holder.kill()
        holder.wait(timeout=10)


def test_text_in_a_language_no_voice_covers_is_text_language_uncovered(tmp_path):
    """The engine speaks the text it is given; a language it cannot voice is named."""
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "uncovered", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}],
                                     "text_language": "ja"},
                         "outputs_dir": str(tmp_path / "out")})
    assert [e["code"] for e in result["errors"]] == ["text_language_uncovered"], result
    assert "does not translate" in result["errors"][0]["detail"]


def test_two_targets_for_one_language_are_refused_before_any_slot_is_claimed(tmp_path):
    """The duplicate-slot guard sits under a builder that will not hand it a duplicate.

    Two targets for one language are refused earlier as run_failed, and duplicating the
    builder's own reports leaves the run ok - so output_slot_duplicate is not reachable
    through the public API. This asserts the refusal that makes it so, which is the
    measured statement the coverage record carries for that row.
    """
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "dup", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"},
                                                   {"tag": "en", "voice": "tone-ar"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert [e["code"] for e in result["errors"]] == ["run_failed"], result
    assert result["outputs"] == []


def test_a_container_that_states_no_duration_is_refused_not_guessed(tmp_path):
    """The reviewer's case at a rate that is not 25, so this test can fail for its own defect.

    A valid H.264 elementary stream carries no duration field and no trustworthy rate:
    ffprobe prints N/A for the duration and an invented frame rate - 25/1 for a 10 fps file.
    Dividing a frame count by that rate measured a genuine 2 s picture as 0.8 s and refused
    it as video_too_short, a confident number that blamed the document. The refusal is back
    and it is measure_failed, which says the length could not be determined.
    """
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not on the path")
    raw = str(tmp_path / "raw10.h264")
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=160x120:r=10:d=2", "-c:v", "libx264",
            "-f", "h264", raw)
    from tts_engine import audio
    assert audio.probe_duration_ms(raw) == 0, audio.probe_duration_ms(raw)

    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run({"job_id": "raw", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(src)},
                                    {"kind": "video", "path": raw}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}],
                                     "video": raw},
                         "outputs_dir": str(tmp_path / "out")})
    codes = [e["code"] for e in result.get("errors", [])]
    assert codes == ["measure_failed"], result
    detail = result["errors"][0]["detail"]
    assert "could not be read" in detail and "too short" not in detail, detail


def test_a_measurement_the_machine_cannot_make_is_measure_failed(tmp_path):
    """A file the machine cannot measure at all is the machine's code, not the document's."""
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"\x00" * 64)
    from tts_engine import audio
    original = audio.probe_duration_ms
    audio.probe_duration_ms = lambda path: 0
    try:
        engine = contract.Engine(state_path=str(tmp_path / "state.json"))
        result = engine.run({"job_id": "unmeasurable", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)},
                                        {"kind": "video", "path": str(video)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}],
                                         "video": str(video)},
                             "outputs_dir": str(tmp_path / "out")})
    finally:
        audio.probe_duration_ms = original
    assert [e["code"] for e in result["errors"]] == ["measure_failed"], result
    assert "could not be read" in result["errors"][0]["detail"]


def test_mux_says_the_write_failed_not_the_picture(tmp_path):
    """mux is a code about the write. A tool that fails gets that code, and the same input
    muxes cleanly the moment the tool works."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not on the path")
    video = str(tmp_path / "v.mp4")
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=160x120:d=4",
            "-f", "lavfi", "-i", "sine=duration=4", "-shortest",
            "-c:v", "libx264", "-c:a", "aac", video)
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    original = contract.mux_dub

    def failing(*args, **kwargs):
        raise RuntimeError("the encoder was killed")

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = {"job_id": "mux", "operation": "dub",
           "inputs": [{"kind": "subtitles", "path": str(src)},
                      {"kind": "video", "path": video}],
           "options": {"provider": "tone", "video": video,
                       "languages": [{"tag": "en", "voice": "tone-en"}]},
           "outputs_dir": str(tmp_path / "out")}
    contract.mux_dub = failing
    try:
        failed_run = engine.run(dict(job))
    finally:
        contract.mux_dub = original
    assert [e["code"] for e in failed_run["errors"]] == ["mux"], failed_run
    assert "encoder was killed" in failed_run["errors"][0]["detail"]
    clean = engine.run(dict(job, job_id="mux-clean", outputs_dir=str(tmp_path / "out2")))
    assert clean["status"] == "ok", clean


def test_verify_says_this_output_failed_its_own_check(tmp_path):
    """verify is the engine's own readback refusing an output, and it names the reason."""
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    original = contract.verify_dir

    def refusing(dub_dir):
        return {"ok": False, "reasons": ["the wav is 40 ms shorter than the report says"],
                "files": {}, "outputs": {},
                "onset_offset_ms": {"mean_abs": None, "max_abs": None}}

    contract.verify_dir = refusing
    try:
        engine = contract.Engine(state_path=str(tmp_path / "state.json"))
        result = engine.run({"job_id": "verify", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}]},
                             "outputs_dir": str(tmp_path / "out")})
    finally:
        contract.verify_dir = original
    assert [e["code"] for e in result["errors"]] == ["verify"], result
    assert "shorter than the report says" in result["errors"][0]["detail"]


def test_provider_unavailable_is_about_reaching_the_provider(tmp_path):
    """provider_unavailable is the engine not getting a provider, not the text being wrong."""
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    original = contract.get_provider

    def missing(*args, **kwargs):
        raise RuntimeError("no provider named that is wired into this build")

    contract.get_provider = missing
    try:
        engine = contract.Engine(state_path=str(tmp_path / "state.json"))
        result = engine.run({"job_id": "no-provider", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}]},
                             "outputs_dir": str(tmp_path / "out")})
    finally:
        contract.get_provider = original
    assert [e["code"] for e in result["errors"]] == ["provider_unavailable"], result


@pytest.mark.parametrize("code", ["state_lock_timeout", "state_unreadable", "state_write"])
def test_the_state_warnings_are_about_the_store_not_the_delivery(tmp_path, code):
    """Each of the three state warnings, on a run whose delivery is still published.

    A machine-caused failure - the store cannot be written - must not fail the run: the files
    are there and the warning names which of the three things went wrong. The engine picks
    the code from the store's own message, so the message is the input here.
    """
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nhello there\n", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = engine.state.update

    def refusing(payload):
        raise OSError("%s: the state directory went away" % code)

    engine.state.update = refusing
    try:
        result = engine.run({"job_id": "state", "operation": "dub",
                             "inputs": [{"kind": "subtitles", "path": str(src)}],
                             "options": {"provider": "tone",
                                         "languages": [{"tag": "en", "voice": "tone-en"}]},
                             "outputs_dir": str(tmp_path / "out")})
    finally:
        engine.state.update = original
    assert result["status"] == "ok", result
    assert result["outputs"], "the delivery was lost with the state write"
    assert any(w.split(":", 1)[0] == code for w in result["warnings"]), result["warnings"]
