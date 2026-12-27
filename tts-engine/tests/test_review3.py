"""One test per finding of the third review: the paths that returned success
with the wrong audio, the two-runs-in-one-directory collision, cancellation and
unbounded subprocesses, packaging junk, and rate limiting.

Each of these fails on the tree as the reviewer found it, and passes after the
fix. Where a check could pass for the wrong reason (the pacing test, for one),
the test also shows the unfixed behaviour failing.
"""
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

import numpy as np
import pytest

from tts_engine import audio
from tts_engine import contract
from tts_engine.api import DubRequest, dub_async
from tts_engine.dub import (MAX_CPS, DubOptions, NoUsableAudio, RunCancelled,
                            cue_audio_problem,
                            dub_file)
from tts_engine.models import SynthResult
from tts_engine.providers.base import TTSProvider
from tts_engine.providers.tone import ToneProvider
from tts_engine.verify import verify_dir

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Long enough that a 60-character cap truncates it, and long enough that the
# characters-per-second bound has something to measure.
LONG_LINE = ("The quick brown fox jumps over the lazy dog while the engine waits "
             "for the provider to answer with the rest of this sentence.")
assert len(LONG_LINE) == 125

# Three lines that fit their slots at the tone provider's 15 characters per
# second, so a healthy run verifies clean.
FIT_LINES = ["A short line for the first cue.",
             "The second line is spoken whole.",
             "And a third line, also short."]
SRT_FIT = "\n".join(
    f"{i}\n00:00:{start:02d},300 --> 00:00:{end:02d},000\n{line}\n"
    for i, (line, start, end) in enumerate(
        zip(FIT_LINES, (0, 3, 6), (2, 5, 8)), start=1))

SRT_LONG = """1
00:00:00,300 --> 00:00:12,000
{long}

2
00:00:12,300 --> 00:00:15,000
The second line is spoken whole.

3
00:00:15,300 --> 00:00:18,000
And a third line, also short.
""".replace("{long}", LONG_LINE)

# Twelve cues: long enough that a cancel at one or two seconds lands in the
# middle of synthesis rather than after it.
SRT_MANY = "\n".join(
    f"{i}\n00:00:{2 * i:02d},300 --> 00:00:{2 * i + 1:02d},000\nLine number {i} is short.\n"
    for i in range(1, 13))


def write_srt(tmp_path, text, name="in.srt"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / name
    src.write_text(text, encoding="utf-8")
    return str(src)


def dub(srt_path, out_dir, provider, cancel=None, **kwargs):
    opts = DubOptions(voice="tone-ar", out_dir=str(out_dir), provider="tone",
                      allow_script_mismatch=True, **kwargs)
    return asyncio.run(dub_file(srt_path, opts, provider, cancel=cancel))


def srt_text(path):
    """The retimed subtitles with line wrapping removed, so text can be compared."""
    return " ".join(open(path, encoding="utf-8").read().split())


class SilentForOne(ToneProvider):
    """Speaks the tone, except for one cue, which it answers with pure silence."""

    def __init__(self, trigger: str = "quick brown"):
        super().__init__()
        self.trigger = trigger

    async def synthesize(self, text, voice, out_path):
        result = await super().synthesize(text, voice, out_path)
        if self.trigger in text:
            dur = result.duration_ms
            silence = np.zeros(int(self.sr * dur / 1000), dtype=np.int16)
            audio.write_wav(out_path, silence, self.sr)
            return SynthResult(audio_path=out_path, duration_ms=dur, words=result.words,
                               provider=self.name, voice=voice)
        return result


class Truncating(ToneProvider):
    """A provider with a per-request character cap, like a paid API has."""

    def __init__(self, cap: int = 60, chars_per_second: float = 15.0):
        super().__init__(chars_per_second=chars_per_second)
        self.cap = cap

    async def synthesize(self, text, voice, out_path):
        result = await super().synthesize(text[: self.cap], voice, out_path)
        result.provider = self.name
        return result


# --------------------------------------------------------------------------
# Item 1: a cue that produced nothing usable is failed, not skipped or ok
# --------------------------------------------------------------------------

def test_a_cue_that_produced_silence_is_failed_not_skipped(tmp_path):
    src = write_srt(tmp_path / "case", SRT_LONG)
    report = dub(src, tmp_path / "out", SilentForOne())
    cue1 = next(c for c in report["cues"] if c["index"] == 1)
    assert cue1["status"] == "failed", cue1["status"]
    assert cue1["speech_ms"] == 0
    assert report["totals"]["failed"] == 1
    assert any("no usable audio" in w for w in report["warnings"]), report["warnings"]
    # the other two cues are untouched
    assert [c["status"] for c in report["cues"] if c["index"] != 1] == ["ok", "ok"]
    # and the run cannot come back verified
    checks = verify_dir(report["out_dir"])
    assert checks["ok"] is False
    assert any("failed to synthesize" in r for r in checks["reasons"]), checks["reasons"]
    # the line stays in the subtitles: nothing is silently dropped
    assert LONG_LINE in srt_text(report["files"]["srt"])


def test_a_truncated_line_is_failed_by_the_characters_per_second_bound(tmp_path):
    src = write_srt(tmp_path / "case", SRT_LONG)
    report = dub(src, tmp_path / "out", Truncating(cap=60))
    cue1 = next(c for c in report["cues"] if c["index"] == 1)
    assert cue1["status"] == "failed"
    assert report["totals"]["failed"] >= 1
    warnings = " ".join(report["warnings"])
    assert "characters per second" in warnings, warnings
    assert "above the" in warnings
    checks = verify_dir(report["out_dir"])
    assert checks["ok"] is False
    # the subtitle still carries the whole line: the failure is visible, not a
    # quiet shortening of what the viewer reads
    assert LONG_LINE in srt_text(report["files"]["srt"])


def test_a_truncated_line_is_caught_even_when_its_pace_looks_plausible(tmp_path):
    """Slow speech over 60 of 125 characters passes the rate bound; coverage catches it."""
    src = write_srt(tmp_path / "case", SRT_LONG)
    report = dub(src, tmp_path / "out", Truncating(cap=60, chars_per_second=6.0))
    cue1 = next(c for c in report["cues"] if c["index"] == 1)
    assert cue1["status"] == "failed"
    assert any("spoke" in w and "% of" in w for w in report["warnings"]), report["warnings"]


def test_the_bounds_themselves():
    # 81 characters in 300 ms is not speech anyone can produce
    assert "characters per second" in cue_audio_problem("x" * 81, 300)
    # the reviewer's 132-character line answered with 4060 ms
    assert "characters per second" in cue_audio_problem("y" * 132, 4060)
    # and 132 characters over 9 s is ordinary speech, so it passes
    assert cue_audio_problem("z" * 132, 9000) == ""
    # nothing at all, and a sliver, both fail
    assert "no usable audio" in cue_audio_problem("hello there", 0)
    assert "floor" in cue_audio_problem("hello there", 60)
    # too slow for the characters given
    assert "below the" in cue_audio_problem("w" * 40, 20000)
    # a bound stated as a number this engine can be held to
    assert 18.0 < MAX_CPS <= 30.0


def test_a_silent_clip_is_not_mistaken_for_speech_of_the_right_length():
    """The trim step cannot see this: an all-silent clip has no peak to trim to."""
    silence = np.zeros(audio.SR, dtype=np.int16)
    assert audio.audible_ms(silence) == 0
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(audio.SR) / audio.SR) * 32767)
    assert audio.audible_ms(tone.astype(np.int16)) >= 900


# --------------------------------------------------------------------------
# Item 2: two runs in one state directory must not share clip names
# --------------------------------------------------------------------------

def test_two_runs_in_one_directory_keep_their_clips_apart(tmp_path):
    out = tmp_path / "out"
    other = SRT_FIT.replace("A short line for the first cue.",
                            "A different opening line entirely.")
    src_a = write_srt(tmp_path / "a", SRT_FIT)
    src_b = write_srt(tmp_path / "b", other)
    first = dub(src_a, out, ToneProvider())
    second = dub(src_b, out, ToneProvider())
    assert first["clips_dir"] != second["clips_dir"]
    assert first["clips_dir"].startswith("clips")
    dir_a = os.path.join(str(out), first["clips_dir"])
    dir_b = os.path.join(str(out), second["clips_dir"])
    assert os.path.isdir(dir_a) and os.path.isdir(dir_b)
    clip_a = os.path.join(dir_a, os.path.basename(first["cues"][0]["clip"]))
    clip_b = os.path.join(dir_b, os.path.basename(second["cues"][0]["clip"]))
    assert os.path.getsize(clip_a) != os.path.getsize(clip_b)
    # a third run of the first source reuses its own namespace, so it is
    # reproducible rather than merely unique
    third = dub(src_a, out, ToneProvider())
    assert third["clips_dir"] == first["clips_dir"]
    # each run's report points at its own clips and verifies against them
    for report in (first, second, third):
        checks = verify_dir(report["out_dir"])
        assert checks["ok"] is True, checks["reasons"]


def test_two_runs_in_one_directory_with_dropped_clips_do_not_collide(tmp_path):
    out = tmp_path / "out"
    src = write_srt(tmp_path / "case", SRT_FIT)
    first = dub(src, out, ToneProvider(), keep_clips=False)
    second = dub(src, out, ToneProvider(), keep_clips=False)
    assert first["clips_dir"] == second["clips_dir"]
    # both runs deleted their own clips, and the empty clips directory went too
    assert not os.path.exists(os.path.join(str(out), first["clips_dir"]))


# --------------------------------------------------------------------------
# Item 3: cancellation is an outcome, and no subprocess runs unbounded
# --------------------------------------------------------------------------

class Slow(ToneProvider):
    def __init__(self, delay: float = 0.35):
        super().__init__()
        self.delay = delay
        self.started = 0

    async def synthesize(self, text, voice, out_path):
        self.started += 1
        await asyncio.sleep(self.delay)
        return await super().synthesize(text, voice, out_path)


@pytest.mark.parametrize("after_cues", [1, 2])
def test_a_cancelled_run_comes_back_cancelled_and_never_verified(tmp_path, after_cues):
    """The cancel is armed on cues started, not on a stopwatch.

    A wall-clock predicate becomes a different test on a machine slow enough that the
    preparation alone passes the threshold: the cancel then fires before the first cue and
    the run is cancelled before any work, which is not the case this test is named for.
    """
    src = write_srt(tmp_path / "case", SRT_MANY)
    provider = Slow()
    with pytest.raises(RunCancelled) as err:
        dub(src, tmp_path / "out", provider, max_parallel=1,
            cancel=lambda: provider.started >= after_cues)
    assert provider.started >= after_cues, "the cancel fired before any cue started"
    assert "cancelled" in str(err.value)
    out = tmp_path / "out"
    assert not os.path.exists(out / "report.json"), "a cancelled run wrote a report"
    assert not os.path.exists(out / "dub.mp3"), "a cancelled run produced audio"
    with pytest.raises(FileNotFoundError):
        verify_dir(str(out))
    # it stopped in the middle of the run instead of finishing it
    assert provider.started < len(range(1, 8)), (
        f"{provider.started} cues started; the run was not stopped part way")


def test_a_cancel_that_lands_after_synthesis_still_stops_the_run(tmp_path):
    """Cancellation used to exist only while cues were being synthesized.

    Here the request to stop arrives the moment the last cue finishes, so every
    remaining stage - trimming, placement, rendering, mixing, encoding - has to
    notice it. A run that ignores it finishes and writes a report claiming a
    result nobody waited for.
    """
    src = write_srt(tmp_path / "case", SRT_FIT)

    class ArmsAtTheEnd(ToneProvider):
        def __init__(self):
            super().__init__()
            self.calls = 0
            self.armed = False

        async def synthesize(self, text, voice, out_path):
            result = await super().synthesize(text, voice, out_path)
            self.calls += 1
            if self.calls == len(FIT_LINES):
                self.armed = True
            return result

    provider = ArmsAtTheEnd()
    with pytest.raises(RunCancelled) as err:
        dub(src, tmp_path / "out", provider, cancel=lambda: provider.armed)
    assert "cancelled" in str(err.value)
    assert not os.path.exists(tmp_path / "out" / "report.json")
    assert not os.path.exists(tmp_path / "out" / "dub.mp3")


def test_cancellation_is_checked_at_every_stage():
    """The stage checks are what make a cancel after synthesis mean anything."""
    source = open(os.path.join(ROOT, "tts_engine", "dub.py"), encoding="utf-8").read()
    for stage in ("trimming", "placement", "rendering", "mixing", "encoding",
                  "writing the report"):
        assert f'_check_cancel(cancel, "{stage}")' in source, stage


def test_the_api_reports_cancellation_as_a_failed_outcome(tmp_path):
    """The cancel arms on cues started, not on a stopwatch: a wall-clock predicate becomes
    a cancel-before-any-work test on a slow machine, and every assertion here still passes."""
    src = write_srt(tmp_path / "case", SRT_MANY)
    provider = Slow()
    request = DubRequest(subtitles=src, out_dir=str(tmp_path / "out"),
                         languages=["ar"], provider="tone", allow_script_mismatch=True)
    result = asyncio.run(dub_async(request, provider,
                                   cancel=lambda: provider.started >= 2))
    assert provider.started >= 2, "the cancel fired before any cue started"
    assert result.ok is False
    assert result.cancelled is True
    assert result.outputs == {}
    assert "cancelled" in result.reason


def test_the_cli_reports_cancellation_with_its_own_exit_code(tmp_path, monkeypatch):
    from tts_engine import cli
    src = write_srt(tmp_path / "case", SRT_FIT)

    def boom(*args, **kwargs):
        raise RunCancelled("cancelled during synthesis")

    monkeypatch.setattr(cli, "_dub", boom)
    code = cli.main(["dub", "--srt", src, "--voice", "tone-ar", "--provider", "tone",
                     "--out", str(tmp_path / "out"), "--allow-script-mismatch"])
    assert code == 3


@pytest.mark.skipif(shutil.which("sleep") is None,
                    reason="needs a sleep binary on PATH; Windows without Git usr/bin has none")
def test_a_hung_subprocess_is_killed_at_its_bound():
    start = time.monotonic()
    with pytest.raises(RuntimeError) as err:
        audio._run(["sleep", "5"], timeout=0.4)
    assert "time limit" in str(err.value)
    assert time.monotonic() - start < 3.0


def test_every_subprocess_call_carries_a_timeout():
    """A guard on the source itself: no ffmpeg or ffprobe call without a bound."""
    for name in ("audio.py", "mux.py"):
        path = os.path.join(ROOT, "tts_engine", name)
        source = open(path, encoding="utf-8").read()
        calls = [m.start() for m in re.finditer(r"(?<!def )_run\(", source)]
        assert calls, name
        for pos in calls:
            window = source[pos: pos + 500]
            call = window[: window.index(")\n")] if ")\n" in window else window
            assert "timeout=" in call, f"{name}: unbounded call at {source[pos:pos + 70]!r}"
    assert audio.tool_timeout(5.0) == 5.0
    os.environ["TTS_TOOL_TIMEOUT_S"] = "7"
    try:
        assert audio.tool_timeout(5.0) == 7.0
    finally:
        del os.environ["TTS_TOOL_TIMEOUT_S"]


def test_the_streaming_child_has_a_watchdog():
    """stream_pcm_blocks must bound its own child, not only the blocking calls."""
    source = open(os.path.join(ROOT, "tts_engine", "audio.py"), encoding="utf-8").read()
    body = source[source.index("def stream_pcm_blocks"):]
    assert "Timer(" in body, "no watchdog on the streaming child"
    assert "kill()" in body


# --------------------------------------------------------------------------
# Item 6: the adapter owns retry and pacing, and the engine honours its rate
# --------------------------------------------------------------------------

class RateLimited(RuntimeError):
    """A refusal from the provider, not a fault in the request."""


class Counting(ToneProvider):
    """Records when each request started, and enforces a quota the way a paid API does."""

    def __init__(self, per_second: float = 0.0):
        super().__init__()
        self.starts = []
        self.refused = 0
        self.requests_per_second = per_second

    async def synthesize(self, text, voice, out_path):
        now = time.monotonic()
        if self.requests_per_second:
            recent = [t for t in self.starts if now - t < 1.0]
            if len(recent) >= max(1, int(self.requests_per_second)):
                self.refused += 1
                raise RateLimited("429 Too Many Requests")
        self.starts.append(now)
        return await super().synthesize(text, voice, out_path)

    def is_rate_limit(self, exc):
        return isinstance(exc, RateLimited)


def test_the_engine_paces_requests_to_the_rate_the_adapter_declares(tmp_path):
    src = write_srt(tmp_path / "case", SRT_FIT)
    provider = Counting(per_second=2.0)
    provider.retry_attempts = 3
    provider.retry_delays = (0.05, 0.1)
    provider.rate_limit_backoff_s = 0.1
    report = dub(src, tmp_path / "out", provider, max_parallel=4)
    assert provider.refused == 0, f"{provider.refused} request(s) hit the declared quota"
    assert report["totals"]["spoken"] == 3
    gaps = [b - a for a, b in zip(provider.starts, provider.starts[1:])]
    assert gaps and min(gaps) >= 0.45, gaps       # 2/s means at least 0.5 s apart
    assert any("requests per second" in w for w in report["warnings"]), report["warnings"]


def test_without_pacing_the_same_provider_refuses_the_burst(tmp_path):
    """The test above only means something if unpaced requests really do burst."""
    src = write_srt(tmp_path / "case", SRT_FIT)
    provider = Counting(per_second=2.0)

    async def no_pacing():
        return None

    provider.pace = no_pacing
    provider.retry_attempts = 1
    report = dub(src, tmp_path / "out", provider, max_parallel=4)
    assert provider.refused >= 1, "an unpaced burst was not refused, so the quota is not real"
    assert report["totals"]["failed"] >= 1


def test_a_refusal_slows_the_run_instead_of_losing_the_cues(tmp_path):
    src = write_srt(tmp_path / "case", SRT_FIT)

    class RefusesTwice(Counting):
        async def synthesize(self, text, voice, out_path):
            if self.refused < 2:
                self.refused += 1
                raise RateLimited("429 Too Many Requests")
            return await ToneProvider.synthesize(self, text, voice, out_path)

    provider = RefusesTwice()
    provider.retry_attempts = 4
    provider.retry_delays = (0.01, 0.01, 0.01)
    provider.rate_limit_backoff_s = 0.02
    report = dub(src, tmp_path / "out", provider, max_parallel=4)
    assert provider.refused == 2
    assert report["totals"]["spoken"] == 3
    assert report["totals"]["failed"] == 0
    assert any("rate limiting" in w for w in report["warnings"]), report["warnings"]


def test_a_provider_that_keeps_refusing_fails_loudly(tmp_path):
    src = write_srt(tmp_path / "case", SRT_FIT)

    class AlwaysRefuses(Counting):
        async def synthesize(self, text, voice, out_path):
            self.refused += 1
            raise RateLimited("429 Too Many Requests")

    provider = AlwaysRefuses()
    provider.retry_attempts = 2
    provider.retry_delays = (0.01,)
    provider.rate_limit_backoff_s = 0.02
    # r2: every cue failing is a failed run that publishes nothing, so the
    # refusal cannot land on top of a previous good dub.
    with pytest.raises(NoUsableAudio) as caught:
        dub(src, tmp_path / "out", provider, max_parallel=2)
    assert "429" in str(caught.value), str(caught.value)
    published = os.listdir(str(tmp_path / "out")) if os.path.exists(str(tmp_path / "out")) else []
    assert published == [], f"a fully failed run published {published}"


def test_the_retry_and_pacing_contract_has_a_single_attempt_default():
    class Bare(TTSProvider):
        async def list_voices(self):
            return []

        async def synthesize(self, text, voice, out_path):
            raise AssertionError("not used")

    bare = Bare()
    assert bare.retry_attempts == 1
    assert bare.declared_interval_s() == 0.0
    assert bare.is_rate_limit(RateLimited("429")) is False
    assert bare.retryable(RateLimited("429")) is False
    asyncio.run(bare.pace())          # no quota, no cooldown: pacing is a no-op


# --------------------------------------------------------------------------
# Item 5: the archive holds source, tests, documentation, licence text or a
# declared data file, and every .py in it imports cleanly
# --------------------------------------------------------------------------

sys.path.insert(0, os.path.join(ROOT, "tools"))
import archive_policy  # noqa: E402  the rule the packer itself applies

SKIP_DIRS = set(archive_policy.PACKER_CLEANS) | {".git"}


def _tree_files():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            yield os.path.relpath(os.path.join(base, name), ROOT)


def test_the_tree_holds_only_source_tests_docs_licence_and_data():
    junk = []
    for rel in _tree_files():
        name = os.path.basename(rel)
        reason = archive_policy.refusal(rel)
        if reason:
            junk.append(f"{rel}: {reason}")
        # One letter only was too narrow: archive_policy.refusal returns None for
        # _region_aa.py and _region_a2.py, so this regex is the only thing holding the claim
        # its test name makes. It now covers every fragment shape the name can take.
        assert not re.match(r"^_region_[a-z0-9]+\.py$", name), rel
    assert not junk, f"unexpected files in the archive: {junk}"


def test_a_shell_script_is_allowed_only_under_tools():
    # The allowance is narrow on purpose: tools/pack.sh ships because the guard
    # must travel with the tree it guards, and a script anywhere else is still an
    # unexpected file. A nested script under tools/ is allowed, deliberately.
    assert archive_policy.allowed("tools/pack.sh")
    assert archive_policy.allowed("tts_engine/tools/pack.sh")   # how the archive names it
    assert archive_policy.allowed("tools/deep/x.sh")
    assert not archive_policy.allowed("pack.sh")
    assert not archive_policy.allowed("tts_engine/sneak.sh")
    assert not archive_policy.allowed("tests/helper.sh")
    assert not archive_policy.allowed("tools/pack.bat")


def test_a_file_named_LICENSE_ships_from_anywhere():
    # A deliberate limit, held here so it is a decision and not an oversight: the
    # policy judges a file by name and suffix and never reads its contents, and the
    # name allowlist is checked first. So a shebang file called LICENSE ships from
    # any directory. It is not a .sh and it is not executable by name; a policy
    # that read contents to catch it would be a different and much worse policy.
    assert archive_policy.allowed("LICENSE")
    assert archive_policy.allowed("samples/LICENSE")
    assert archive_policy.allowed("tts_engine/LICENSE")
    # the name rule does not reach a script under any other name
    assert not archive_policy.allowed("samples/run.sh")


def test_the_policy_refuses_a_script_from_a_directory_the_walker_skips():
    # The reviewer's case, asked of the policy directly: a file under .cache/ is
    # refused by name rather than made invisible by a filtered walk.
    offenders = archive_policy.check_paths(
        ["tts_engine/.cache/evil.sh", "tts_engine/out/x.py", "tts_engine/.git/config"])
    assert len(offenders) == 3, offenders
    assert ".cache/evil.sh" in offenders[0][0]
    assert "never ships" in offenders[0][1]


def _refresh_manifest(root):
    """Regenerate the manifest of a fixture copy after changing a shipped file.

    The manifest carries `build`, which is a hash over the shipped files, so a fixture
    that re-baselines its own copy invalidates the copied manifest. Refreshing it with
    the package's own code is what the packer requires of any real tree, and a fixture
    that skipped this would fail at the manifest check and never reach the rule it was
    built to test.
    """
    import tempfile

    state = os.path.join(tempfile.mkdtemp(), "state.json")
    code = ("import json, os, sys; sys.path.insert(0, sys.argv[1]);"
            "from tts_engine import contract;"
            "m = contract.Engine(state_path=sys.argv[2]).build_manifest();"
            "open(os.path.join(sys.argv[1], 'manifest.json'), 'w', encoding='utf-8')"
            ".write(json.dumps(m, indent=2, ensure_ascii=False) + chr(10))")
    done = subprocess.run([sys.executable, "-c", code, str(root), state],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]


def test_the_packer_refuses_a_script_from_a_directory_the_walker_skips(tmp_path):
    # The end-to-end form: the packer is the thing that decides what ships, so
    # the refusal has to come from it, on a tree that really holds the file.
    import shutil

    copy = tmp_path / "tree"
    # Copy the tree the packer would pack, and nothing a run left behind. The
    # mutation journal is in the tree whenever this test runs under the table, and
    # a journal in the copy makes the packer refuse for that reason before the
    # policy is ever asked - which is how this test first went red for the wrong
    # reason. A fixture that carries run state into itself tests the state, not
    # the rule.
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(
        *sorted(set(archive_policy.PACKER_CLEANS) | {"out", ".git",
                                                    ".mutation-in-progress.json"})))
    # Re-baseline the copy first, so the only guard that can refuse it is the
    # policy: otherwise a mutation of the policy itself would be masked by the
    # baseline check noticing that a source file changed, and this test would go
    # red for a reason that says nothing about what it claims.
    # Order matters now that the manifest carries `build`: the last change to a
    # shipped file must come before the manifest is refreshed, or the packer refuses
    # at the manifest check and the rule under test is never reached.
    evil = copy / ".cache" / "evil.sh"
    evil.parent.mkdir(parents=True, exist_ok=True)
    evil.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    base = subprocess.run([sys.executable, str(copy / "tools" / "mutation_check.py"),
                           "--write-baseline"], capture_output=True, text=True, cwd=str(copy))
    assert base.returncode == 0, base.stderr[-2000:]
    _refresh_manifest(copy)
    done = subprocess.run(["sh", str(copy / "tools" / "pack.sh"), "--check"],
                          capture_output=True, text=True, cwd=str(copy))
    out = done.stderr + done.stdout
    # Assert on the policy's own words - the section sentence, the file name and
    # the reason - not on the exit code alone. pack.sh stops at the first section
    # that refuses, so a different guard getting there first (a broken manifest,
    # a stale baseline, a measurements mismatch) gives exit 3 with none of these
    # strings present, and this test then FAILS. That is the property worth
    # keeping: a different guard can only make this fail, never make it pass.
    # Exit 3 by itself would be satisfied by any refusal at all, and would prove
    # that something refused rather than that the packer applied the policy.
    assert done.returncode == 3, (
        f"the packer accepted a tree holding .cache/evil.sh (exit {done.returncode}); "
        "the policy did not refuse it:\n" + out[-1500:])
    assert "this tree holds files the archive policy refuses" in out, out[-2000:]
    assert ".cache/evil.sh" in out, out[-2000:]
    assert "never ships" in out, out[-2000:]        # the policy's own reason


def test_the_packer_accepts_the_tree_as_it_stands():
    done = subprocess.run(["sh", os.path.join(ROOT, "tools", "pack.sh"), "--check"],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, (
        f"the packer refused the tree as it stands (exit {done.returncode}):\n"
        + (done.stdout + done.stderr)[-2000:]
        + "\nTwo things put this red and the diff above tells them apart:\n"
          "  1. a shipped source was edited on purpose and the baseline no longer describes it -\n"
          "     regenerate it with: python3 tools/mutation_check.py --write-baseline\n"
          "  2. a shipped source changed and nobody meant it to - read the diff and find out what,\n"
          "     and do not re-baseline until you can name the edit behind every file in that list.\n"
          "Re-baselining without reading the diff is how a real mismatch gets hidden.")

def test_every_python_file_compiles_and_imports():
    files = [rel for rel in _tree_files() if rel.endswith(".py")]
    assert len(files) >= 15
    for rel in files:
        source = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        compile(source, rel, "exec")      # a fragment that cannot even parse fails here
    modules = sorted(
        rel[:-3].replace(os.sep, ".") for rel in files
        if rel.startswith("tts_engine" + os.sep) and not rel.endswith("__main__.py")
    )
    code = ("import importlib\n"
            "for name in %r:\n"
            "    importlib.import_module(name)\n"
            "print('imported', len(%r))\n" % (modules, modules))
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=env, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    assert f"imported {len(modules)}" in done.stdout


def test_the_licence_texts_named_are_the_ones_shipped():
    folder = os.path.join(ROOT, "LICENSES")
    assert os.path.isdir(folder)
    names = set(os.listdir(folder))
    for required in ("README.md", "edge-tts-LICENSE.txt", "LGPL-3.0.txt", "GPL-3.0.txt",
                     "numpy-LICENSE.txt", "aiohttp-LICENSE.txt", "certifi-LICENSE.txt",
                     "tabulate-LICENSE.txt", "typing_extensions-LICENSE.txt"):
        assert required in names, required
        if required.endswith(".txt"):
            text = open(os.path.join(folder, required), encoding="utf-8").read()
            assert len(text.splitlines()) >= 15, required
    third_party = open(os.path.join(ROOT, "THIRD_PARTY.md"), encoding="utf-8").read()
    assert "LICENSES/" in third_party


def test_the_packer_names_the_archive_root_the_policy_names(tmp_path):
    """The seam a shell script cannot import: what pack.sh names the root versus the policy.

    pack.sh cannot import a Python constant, so it asks the policy for the name. This
    holds the two together by packing a real archive and reading its members, because
    the failure it prevents is silent: a root the policy does not strip means every
    path-specific rule stops matching, and the first symptom is the packer refusing a
    file it ships itself.
    """
    import shutil
    import subprocess
    import zipfile

    copy = tmp_path / "tts-engine"            # deliberately not the policy's name
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(
        *sorted(set(archive_policy.PACKER_CLEANS) | {"out", ".git",
                                                    ".mutation-in-progress.json"})))
    base = subprocess.run([sys.executable, str(copy / "tools" / "mutation_check.py"),
                           "--write-baseline"], capture_output=True, text=True, cwd=str(copy))
    assert base.returncode == 0, base.stderr[-2000:]
    _refresh_manifest(copy)
    done = subprocess.run(["sh", str(copy / "tools" / "pack.sh"), "pack", "rootcheck"],
                          capture_output=True, text=True, cwd=str(copy))
    # Assert that packing happened, not merely that the exit code was 0. A packer that
    # refuses earlier - a stale manifest, a measurements mismatch - makes this test red
    # without ever reaching the root it is about, and a red for another reason reads as
    # evidence either way. That masking happened the first time this test was reverted.
    assert "packed:" in done.stdout, (
        "the packer never reached packing, so this test is not about the archive root:\n"
        + (done.stdout + done.stderr)[-2000:])
    assert done.returncode == 0, (done.returncode, done.stdout[-2000:], done.stderr[-2000:])
    made = sorted(tmp_path.glob("tts_engine_rootcheck_*.zip"))
    assert len(made) == 1, made
    with zipfile.ZipFile(made[0]) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
    assert names, "the archive is empty"
    roots = {name.split("/")[0] for name in names}
    assert roots == {archive_policy.ROOT_NAME}, (
        f"the archive's root is {roots} and the policy names {archive_policy.ROOT_NAME!r}")
    assert not archive_policy.check_paths(names), archive_policy.check_paths(names)


def test_the_build_value_recomputes_from_the_archive(tmp_path):
    """`build` must be recomputable by whoever holds the archive, not only by the tree.

    `build_identity()` walks the tree with exclusions, so any file that exists in the
    checkout and not in the archive would change the value and leave the archive's own
    identity unrecomputable. OCR shipped exactly that: a build hashed over a working
    tree carrying twelve models while the archive carried two. The answer here is
    proved rather than reasoned - pack a real archive, extract it, recompute over the
    extraction with the package's own function, and require the shipped manifest's
    value.
    """
    import json as _json
    import shutil
    import subprocess
    import zipfile

    copy = tmp_path / "tts-engine"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(
        *sorted(set(archive_policy.PACKER_CLEANS) | {"out", ".git",
                                                    ".mutation-in-progress.json"})))
    done = subprocess.run(["sh", str(copy / "tools" / "pack.sh"), "pack", "buildcheck"],
                          capture_output=True, text=True, cwd=str(copy))
    assert "packed:" in done.stdout, (done.stdout + done.stderr)[-2000:]
    made = sorted(tmp_path.glob("tts_engine_buildcheck_*.zip"))
    assert len(made) == 1, made
    unpacked = tmp_path / "unpacked"
    with zipfile.ZipFile(made[0]) as zf:
        zf.extractall(unpacked)
    package = unpacked / archive_policy.ROOT_NAME
    shipped = _json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]);"
            "from tts_engine import contract; print(contract.build_identity())")
    recomputed = subprocess.run([sys.executable, "-c", code, str(package)],
                                capture_output=True, text=True,
                                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    assert recomputed.returncode == 0, recomputed.stderr[-2000:]
    assert recomputed.stdout.strip() == shipped["build"], (
        f"the archive's own value is {recomputed.stdout.strip()} and its manifest says "
        f"{shipped['build']}: the build cannot be recomputed from the archive")


def test_the_archive_holds_only_those_kinds_of_file(tmp_path):
    # The archive is built here, from this tree, so the test asks the same
    # question on any machine: does what we would ship hold only these kinds of
    # file? The rule it asks is the packer's own, from tools/archive_policy.py, so
    # this test cannot pass on a policy the packer does not apply.
    import zipfile

    built = tmp_path / "tts_engine_check.zip"
    with zipfile.ZipFile(built, "w", zipfile.ZIP_DEFLATED) as zf:
        # The root name is the policy's, not this checkout's directory name: a fixture
        # that derives it from os.path.basename(ROOT) asks a different question from the
        # one the packer answers, and a checkout named tts-engine would hide the
        # difference until a real pack refused its own tool.
        for rel in archive_policy.walk_paths(ROOT):
            zf.write(os.path.join(ROOT, rel), os.path.join(archive_policy.ROOT_NAME, rel))
    with zipfile.ZipFile(built) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
    assert names, "the archive is empty"
    offenders = archive_policy.check_paths(names)
    assert not offenders, f"the archive would hold files the policy refuses: {offenders}"
    for name in names:
        assert "__pycache__" not in name and "/.cache/" not in name, name
        assert "_region_" not in name, name


def test_the_build_identity_matches_the_published_vector(tmp_path):
    """The vector the contract pins, so two components cannot disagree.

    Two files, a.txt = b"a\n" and b/c.txt = b"b\n", one line per file ending in
    a single \n, sorted by POSIX path. Sorting the rendered line instead sorts by
    digest, and a missing trailing newline drops a byte: either gives a different
    digest, and a consumer recomputing the identity from a package would name a
    different build than the package names for itself.
    """
    (tmp_path / "b").mkdir()
    (tmp_path / "a.txt").write_bytes(b"a\n")
    (tmp_path / "b" / "c.txt").write_bytes(b"b\n")
    # Handed in reverse order on purpose: the renderer sorts by path, and a renderer
    # that kept the order it was given would put b/c.txt first.
    text = contract.identity_text(str(tmp_path), paths=["b/c.txt", "a.txt"])
    assert text == (
        "87428fc522803d31065e7bce3cf03fe475096631e5e07bbd7a0fde60c4cf25c7  a.txt\n"
        "0263829989b6fd954f72baaf2fc64bc2e2f01d692d4de72986ea808f6e99813f  b/c.txt\n")
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == (
        "3637ddbd6c3126b79c447d967b07e976783abea037e14e545bc9e1d10cf5a9b2")


def test_the_manifest_declares_the_files_the_build_counts(tmp_path):
    """`shipped_paths` is the set `build` is a digest of, so it has to be that set.

    Checked against the tree, not against the function that produced it: every
    declared path exists, and every file on disk is either declared, a cache, or
    the manifest that carries the value. A consumer that recomputes from this list
    must land on the package's own build, and it cannot do that if the list is
    missing a file or names one that is not there.
    """
    declared = contract.Engine(
        state_path=str(tmp_path / "state.json")).build_manifest()["shipped_paths"]
    with open(os.path.join(ROOT, "manifest.json"), encoding="utf-8") as fh:
        shipped_file = json.load(fh)["shipped_paths"]
    assert shipped_file == declared, "the shipped manifest declares a different set from the code"
    assert declared == sorted(declared), "not sorted ascending"
    assert len(set(declared)) == len(declared), "duplicate path"
    for rel in declared:
        assert not rel.startswith("./") and not rel.startswith("/"), rel
        assert not rel.endswith("/"), rel
        assert "\\" not in rel, rel
        assert os.path.isfile(os.path.join(ROOT, rel)), f"declared but absent: {rel}"
    covered = set(declared)
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in contract.NOT_SHIPPED_DIRS]
        for name in files:
            rel = os.path.relpath(os.path.join(base, name), ROOT).replace(os.sep, "/")
            if rel == "manifest.json":
                continue
            # Excluded by directory, not by suffix: a .pyc outside __pycache__ is a
            # file this package would ship, so it must be declared or reported rather
            # than dropped from the check the way a suffix rule would drop it.
            assert rel in covered, f"shipped but not declared: {rel}"
    text = "".join(
        hashlib.sha256(open(os.path.join(ROOT, rel), "rb").read()).hexdigest() + "  " + rel + "\n"
        for rel in declared)
    assert contract.build_identity() == contract.VERSION + "+" + \
        hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def test_the_build_does_not_move_when_a_file_is_added_beside_the_package(tmp_path):
    """The build names the package, not the directory it happens to sit in.

    A consumer is told to trust `build` as the name of the bytes it has. If the value
    came from walking the tree, unpacking the package next to anything else would
    change it while the package was unchanged. Proved by adding a file the manifest
    does not declare and requiring the value to stay.
    """
    import shutil

    copy = tmp_path / "tts_engine"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(
        *sorted(set(archive_policy.PACKER_CLEANS) | {"out", ".git",
                                                    ".mutation-in-progress.json"})))
    before = contract.build_identity(str(copy))
    (copy / "stray.txt").write_text("a file that is not part of the package\n", encoding="utf-8")
    after = contract.build_identity(str(copy))
    # The message is a fixed sentence rather than the two values: this assertion is
    # the one the mutation table records, and a message carrying build values makes
    # the shipped record different on every tree it runs in.
    assert after == before, (
        "a stray file moved the build: the identity is naming the directory rather "
        "than the declared set")
    assert before == contract.build_identity()
    # The other half: regenerating must not adopt the extra file into the
    # declaration, which would move the defect from the identity into the manifest
    # and leave both looking correct.
    assert contract.shipped_paths(str(copy)) == contract.shipped_paths(), (
        "the declaration adopted a file that is not part of the package")


def test_a_finding_names_its_path_in_one_spelling_on_every_platform():
    """A finding that differs by platform is a finding nobody can compare across runs.

    Windows reports a native path with a backslash, and that was the spelling the
    policy put into a finding, so the same refusal read two ways depending on where
    it ran. Everything the policy reports now goes through one spelling.
    """
    windows_spelling = ".cache" + chr(92) + "evil.sh"
    found = archive_policy.check_paths([windows_spelling, ".cache/evil.sh"])
    assert [path for path, _reason in found] == [".cache/evil.sh", ".cache/evil.sh"], found
    assert all("\\" not in path for path, _r in found), found
    assert not [p for p in archive_policy.walk_paths(ROOT) if "\\" in p]


def test_the_baseline_comparison_answers_the_same_for_both_separators():
    """The packer's own comparison, asked with a native path and with a POSIX one.

    The baseline records one spelling. If the comparison walked the tree natively,
    every entry would mismatch on Windows and the packer would refuse a package it
    had just written itself, which is what it did.
    """
    windows_spelling = ["tts_engine" + chr(92) + "contract.py", "tools" + chr(92) + "pack.sh"]
    posix = ["tts_engine/contract.py", "tools/pack.sh"]
    baseline = {"tts_engine/contract.py": "x", "tools/pack.sh": "y"}
    sha = lambda path: baseline[archive_policy.posix(os.path.relpath(path, ROOT))]
    assert archive_policy.baseline_problems(ROOT, baseline, sha, windows_spelling) == []
    assert archive_policy.baseline_problems(ROOT, baseline, sha, posix) == []
    assert (archive_policy.baseline_problems(ROOT, baseline, sha, windows_spelling)
            == archive_policy.baseline_problems(ROOT, baseline, sha, posix))


def test_a_file_prefix_that_cannot_be_a_file_name_is_refused(tmp_path):
    """A prefix becomes a file name, and on Windows some names are not files.

    CON, NUL and COM1 are devices, a colon or star is refused by the filesystem, and
    a trailing dot is silently dropped, so two runs can land on one name. On POSIX
    most of these are ordinary names, which is why the check belongs to the engine
    rather than to the platform it happens to be running on.
    """
    import importlib

    # The package re-exports the `dub` function under the module name, so the
    # module is fetched by name rather than by attribute.
    dub_module = importlib.import_module("tts_engine.dub")

    for bad in ("CON", "nul.txt", "COM1", "LPT9", "a:b", "a*b", "a?b", "bad.", " x", ""):
        with pytest.raises(ValueError):
            dub_module.DubOptions(voice="v", out_dir=str(tmp_path), file_prefix=bad)
    dub_module.DubOptions(voice="v", out_dir=str(tmp_path), file_prefix="dub_ar-EG")


def test_the_manifest_write_retries_a_sharing_violation(tmp_path, monkeypatch):
    """Windows refuses to replace a file another handle holds open for a moment.

    An indexer or a scanner holding the manifest is ordinary, and the state writer
    already retries exactly this. The manifest writer did not, so a transient hold
    became a failed run.
    """
    from tts_engine import contract as contract_module

    engine = contract_module.Engine(state_path=str(tmp_path / "state.json"))
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(32, "The process cannot access the file")
        return real(src, dst)

    monkeypatch.setattr(contract_module.os, "replace", flaky)
    out = engine.refresh_manifest(target_dir=str(tmp_path / "rec"))
    assert calls["n"] >= 3
    assert os.path.isfile(os.path.join(out["target_dir"], "manifest.json"))


def test_no_text_mode_open_in_the_package_omits_its_encoding():
    """A text read without an encoding reads the platform default, and that differs.

    The failure that produced the scan: an Arabic report read with a bare open(),
    which decoded on Linux and raised on an en-US Windows box. The rule is enforced
    by a tool rather than by someone remembering to grep, because a grep for `open(`
    found sixteen lines of which five were not calls at all.
    """
    import importlib

    scanner = importlib.import_module("tools.encoding_scan")
    assert scanner.scan(ROOT) == [], scanner.scan(ROOT)


def test_the_shipped_records_make_no_claim_the_package_cannot_back(tmp_path):
    """A record is a claim, and nothing used to read the ones in this package.

    One of them asserted a gate verdict for eleven cuts that had been true of an
    earlier build and was false of the archive it travelled in. The rule now: a
    shipped record carries no path from the machine that wrote it, and a record of a
    run names the build or the archive it came from. The second half of this test
    proves the scan can still see a bad record, because a check that finds nothing
    because it looks for nothing is the defect it was written to catch.
    """
    import importlib

    scanner = importlib.import_module("tools.record_claims")
    assert scanner.scan(ROOT) == [], scanner.scan(ROOT)

    bad = tmp_path / "tree"
    (bad / "records").mkdir(parents=True)
    (bad / "records" / "leaky.txt").write_text(
        # The fixture must not contain the word the identity rule looks for, or the
        # second half of the check would pass for the wrong reason.
        "a run in /tmp/somewhere/deep, with nothing named at all\n", encoding="utf-8")
    findings = scanner.scan(str(bad))
    assert any("absolute path" in f for f in findings), findings
    assert any("no build line" in f or "no 'build' line" in f for f in findings), findings

    # The third case, and the four that came out of the reviewer's experiments: a
    # record whose claims are self-consistent and whose build matches nothing
    # checkable. Each of these used to pass, and the fourth is the dangerous one,
    # because pasting this tree's build into a record about another build made a
    # stale record look current and the check rewarded it.
    import hashlib as _hashlib
    import json as _json

    (bad / "manifest.json").write_text(
        _json.dumps({"build": "0.4.0+aaaaaaaaaaaa", "contract_version": "1.4"}),
        encoding="utf-8")
    good_hash = _hashlib.sha256(b"an archive").hexdigest()
    good_name = "tts_engine_r16_" + good_hash[:8] + "_2026-12-26.zip"

    def record(build_line="build none", archive=good_hash, name=good_name, contract="1.3",
               historical=True):
        text = [f"run against {name}", f"archive sha256 {archive}", build_line,
                f"contract {contract}", "exit code 0"]
        if historical:
            text.append("A historical record of that build.")
        return "\n".join(text) + "\n"

    good = record()
    (bad / "records" / "leaky.txt").write_text(good, encoding="utf-8")
    # A record that does claim this package's contract and build is allowed, once it
    # says the archive it names is not the one carrying it.
    claimed = record(build_line="build 0.4.0+aaaaaaaaaaaa", contract="1.4")
    claimed += "The archive named above is not the archive that carries this file.\n"
    (bad / "records" / "leaky.txt").write_text(claimed, encoding="utf-8")
    assert scanner.scan(str(bad)) == [], scanner.scan(str(bad))
    (bad / "records" / "leaky.txt").write_text(good, encoding="utf-8")
    assert scanner.scan(str(bad)) == [], scanner.scan(str(bad))
    for label, text, expected in (
            ("a foreign build claiming this contract",
             record(build_line="build 0.4.0+deadbeef0000", contract="1.4"),
             "names a build this package is not"),
            ("no build line at all", record(build_line="exit code 0"), "no 'build' line"),
            ("an archive sha256 no file name carries",
             record(archive="b" * 64, name="tts_engine_r16_cccccccc_2026-12-26.zip"),
             "not the one its file name carries"),
            ("a build named for another contract",
             record(build_line="build 0.4.0+aaaaaaaaaaaa"), "while stating another contract"),
            ("a build version that is not well formed",
             record(build_line="build 0.5", contract="1.4"), "is not a build value"),
            ("this package's contract and build, without saying whose archive it names",
             record(build_line="build 0.4.0+aaaaaaaaaaaa", contract="1.4"),
             "not the one carrying it"),
            ("no archive sha256 line", record(archive="", name="tts_engine.zip"),
             "no 'archive sha256' line")):
        (bad / "records" / "leaky.txt").write_text(text, encoding="utf-8")
        findings = scanner.scan(str(bad))
        # The expected finding, not merely some finding: a case that goes red for a
        # different reason than the one it is about is a case that proves nothing, and
        # it lets the mutation for that reason pass.
        assert any(expected in f for f in findings), (label, expected, findings)

    # A gap recorded in the machine-readable list has to be named in the prose, so a
    # hole cannot be dropped from AUDIT.md while its entry stays in the list.
    (bad / "records" / "known-gaps.json").write_text(
        '{"gaps": [{"id": "G9", "claim": "something unproven"}]}', encoding="utf-8")
    (bad / "AUDIT.md").write_text("no gap named here\n", encoding="utf-8")
    findings = scanner.scan(str(bad))
    assert any("G9 is not named in AUDIT.md" in f for f in findings), findings


def test_the_live_answer_keeps_the_shape_and_the_meaning_of_the_offline_one(tmp_path):
    """live-rule.md licenses a live value to differ; it does not license a schema change.

    The defect this holds shut: offline, `languages` was nine proven entries with a
    human name and a null `voices`; live, it was the provider's whole catalogue, the
    `note` key was gone, and `name` carried the tag instead of the language's name. A
    consumer reading `name` got a human name in one mode and a tag in the other, with
    nothing in the answer saying which.

    Compared with a stub provider rather than the network, because the test that only
    ran when RUN_LIVE_TTS=1 is why 301 green tests coexisted with this.
    """
    from tts_engine.models import Voice

    class Catalogue:
        name = "edge"

        async def list_voices(self):
            return [Voice("ar-EG-SalmaNeural", "ar-EG", "Female", "Salma", "edge"),
                    Voice("it-IT-ElsaNeural", "it-IT", "Female", "Elsa", "edge"),
                    Voice("en-US-AriaNeural", "en-US", "Female", "Aria", "edge")]

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    offline = engine.capabilities(live=False)
    live = engine.capabilities(live=True, provider=Catalogue())

    assert set(offline) == set(live), sorted(set(offline) ^ set(live))
    assert [row["tag"] for row in live["languages"]] == \
        [row["tag"] for row in offline["languages"]], "the proven set changed with the probe"
    for off, on in zip(offline["languages"], live["languages"]):
        assert set(off) == set(on), (off["tag"], sorted(set(off) ^ set(on)))
        for key in off:
            if key == "voices":
                continue
            assert type(off[key]) is type(on[key]), (off["tag"], key, off[key], on[key])
        assert off["name"] == on["name"], "name means one thing or the answer says which"
        assert off["proven"] == on["proven"]
    assert offline["languages"][0]["voices"] is None
    assert isinstance(live["languages"][0]["voices"], list)
    assert offline["voice_catalogue"] is None and isinstance(live["voice_catalogue"], list)


def test_the_published_limit_is_the_one_the_engine_enforces(tmp_path):
    """A published claim the code contradicts is invisible to every check that reads one.

    The manifest said limits.max_minutes was null with the code "not-enforced", and
    ENGINE-NOTES said there was no maximum, while dub.py refused a track over four
    hours. The answer said there was no limit in the very result that refused for
    exceeding it. This asks the code for its limit and the documents for theirs.
    """
    import importlib

    # The package re-exports the `dub` function under the module name.
    dub_module = importlib.import_module("tts_engine.dub")

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    manifest = engine.build_manifest()
    caps = engine.capabilities(live=False)
    limit = manifest["limits"]["max_minutes"]
    assert limit is not None, "the engine enforces a limit and the manifest must publish it"
    assert limit["value"] == dub_module.MAX_TRACK_MS // 60000
    assert limit["unit"] == "minutes"
    assert "max_minutes" not in manifest["not_applicable"], \
        "a limit that is enforced is not a field that does not apply"
    assert caps["limits"]["max_minutes"]["value"] == dub_module.MAX_TRACK_MS // 60000

    long_srt = tmp_path / "long.srt"
    long_srt.write_text("1\n00:00:00,000 --> 05:00:00,000\na line\n", encoding="utf-8")
    result = engine.run({"job_id": "limit", "operation": "dub",
                         "inputs": [{"kind": "subtitles", "path": str(long_srt)}],
                         "options": {"provider": "tone",
                                     "languages": [{"tag": "en", "voice": "tone-en"}]},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert "limit" in result["errors"][0]["detail"]
    # The refusal used to carry `not_applicable: {"limits.max_minutes": "not-enforced"}`
    # in the same answer that refused for exceeding the limit.
    assert "limits.max_minutes" not in result["not_applicable"], result["not_applicable"]


def test_a_cancelled_run_does_not_call_a_file_it_never_read_verified(tmp_path):
    """`verified` means one thing in this engine: read back and compared.

    A cancelled run reported verified true with the readback "produced before the run
    was cancelled" for files it never opened, and a truncated zero-byte file came back
    verified true with size 0. A sentence explaining why the flag is not meaningful,
    beside the flag being true, is the defect.
    """
    report = {"out_dir": str(tmp_path), "voice": "tone-en",
              "files": {"mp3": "dub.mp3", "report_json": "report.json"}}
    (tmp_path / "dub.mp3").write_bytes(b"")          # never read, and empty
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    outputs = engine._outputs_from({"en": report}, lambda *a, **k: None, [])
    assert outputs, outputs
    for output in outputs:
        assert output["verified"] is False, output
        assert output["checks"] == [], output
        assert "not read back" in output["readback"], output


def test_the_publish_path_retries_a_sharing_violation(tmp_path, monkeypatch):
    """A finished run must not fail because something held the target for a moment.

    The state writer and the manifest writer already retry this on Windows; the
    publish path did not, and it is the one that runs after all the work is done.
    """
    import importlib

    dub_module = importlib.import_module("tts_engine.dub")
    staging = tmp_path / "staging"
    out = tmp_path / "out"
    staging.mkdir()
    out.mkdir()
    (staging / "dub.srt").write_text("1\n", encoding="utf-8")
    report = {"out_dir": str(out), "files": {"srt": str(out / "dub.srt")}}
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(32, "The process cannot access the file")
        return real(src, dst)

    monkeypatch.setattr(dub_module.os, "replace", flaky)
    # The produced-file check is not what this test is about; the retry is.
    monkeypatch.setattr(dub_module, "_check_produced", lambda *a, **k: None)
    dub_module._publish(str(staging), str(out), "ns", report, keep_clips=False)
    assert calls["n"] >= 3
    assert (out / "dub.srt").exists()


def test_a_live_capability_question_never_raises_and_reports_that_it_is_not_live(tmp_path):
    """The gate measured an OSError escaping capabilities(live=True) on a blocked host.

    A caller reads a record; it does not wrap a capability question in a try. Whatever
    the engine decides, it returns: here the live probe fails, the answer comes from the
    stored catalogue, and the record says live false rather than claiming a probe it
    could not make.
    """
    class Blocked:
        name = "edge"

        async def list_voices(self):
            raise OSError("network disabled by the conformance gate")

    class Refuses:
        name = "edge"

        async def list_voices(self):
            raise contract.ProviderError("could not list Edge voices and no cached list exists")

    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    # A catalogue is stored first, so a failed probe has something to fall back on. That
    # fallback is what separates the probe's own catch from the guard around the whole
    # answer: without it, a failed probe would come back with no voices at all.
    seeded = engine.capabilities(live=True, provider=_Voices())
    assert seeded["live"] is True
    for provider in (Blocked(), Refuses()):
        answer = engine.capabilities(live=True, provider=provider)
        assert isinstance(answer, dict)
        assert answer["live"] is False, type(provider).__name__
        assert [row["tag"] for row in answer["languages"]] == \
            [tag for tag, _ in contract.PROVEN_LANGUAGES]
        english = [row for row in answer["languages"] if row["tag"] == "en"][0]
        assert english["voices"] and english["voices"][0]["id"] == "en-US-A", (
            "a failed probe did not fall back to the stored catalogue")


def test_a_capability_answer_survives_an_unwritable_store(tmp_path):
    """The catalogue is a cache; the store is not the answer.

    Three states, each one a capability question that must return rather than raise:
    the probe succeeds and only the store fails, the probe fails and the store fails,
    and both fail with no stored catalogue to fall back on.
    """
    import os
    import stat

    class Probe:
        name = "edge"

        def __init__(self, fails=False):
            self.fails = fails

        async def list_voices(self):
            if self.fails:
                raise OSError("network disabled by the conformance gate")
            from tts_engine.models import Voice
            return [Voice("en-US-A", "en-US", "Female", "A", "edge")]

    directory = tmp_path / "locked"
    os.makedirs(directory)
    os.chmod(directory, stat.S_IRUSR | stat.S_IXUSR)
    try:
        engine = contract.Engine(state_path=str(directory / "state.json"))
        answer = engine.capabilities(live=True, provider=Probe())
        assert answer["live"] is True
        english = [row for row in answer["languages"] if row["tag"] == "en"][0]
        assert english["voices"] and english["voices"][0]["id"] == "en-US-A"
        answer = engine.capabilities(live=True, provider=Probe(fails=True))
        assert answer["live"] is False
        assert [row["tag"] for row in answer["languages"]] == \
            [tag for tag, _ in contract.PROVEN_LANGUAGES]
    finally:
        os.chmod(directory, stat.S_IRWXU)

    both = tmp_path / "both"
    both.mkdir()
    (both / "state.json").write_text("not json at all", encoding="utf-8")
    os.chmod(both, stat.S_IRUSR | stat.S_IXUSR)
    try:
        answer = contract.Engine(state_path=str(both / "state.json")).capabilities(
            live=True, provider=Probe(fails=True))
        assert answer["live"] is False
        assert len(answer["languages"]) == len(contract.PROVEN_LANGUAGES)
    finally:
        os.chmod(both, stat.S_IRWXU)


class _Voices:
    """A provider whose probe answers without a network."""

    name = "edge"

    async def list_voices(self):
        from tts_engine.models import Voice
        return [Voice("en-US-A", "en-US", "Female", "A", "edge")]


class _Refuses:
    name = "edge"

    def __init__(self, exc):
        self.exc = exc

    async def list_voices(self):
        raise self.exc


def _answered(answer):
    """The record shape every capability answer must have, whatever went wrong."""
    assert isinstance(answer, dict)
    assert answer["live"] in (True, False)
    assert [row["tag"] for row in answer["languages"]] == \
        [tag for tag, _ in contract.PROVEN_LANGUAGES]
    assert "limits" in answer and "not_applicable" in answer


def test_capabilities_answers_with_an_unreadable_state_file(tmp_path):
    """State 2: the store cannot be read, so nothing can be written either."""
    import os
    import stat
    path = tmp_path / "state.json"
    path.write_text('{"schema": 1, "engines": {}}', encoding="utf-8")
    os.chmod(path, 0)
    try:
        _answered(contract.Engine(state_path=str(path)).capabilities(live=True, provider=_Voices()))
    finally:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def test_capabilities_answers_with_no_state_path_at_all():
    """State 3: the CLI guards a missing --state-dir; the API is a caller too."""
    _answered(contract.Engine(state_path=None).capabilities(live=True, provider=_Voices()))


def test_capabilities_answers_when_the_provider_raises_an_unpredicted_name(tmp_path):
    """State 4: a caller-supplied provider refuses in a name nobody listed."""
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    for exc in (ValueError("bad"), KeyError("locale"), TimeoutError("no answer")):
        _answered(engine.capabilities(live=True, provider=_Refuses(exc)))


def test_capabilities_answers_inside_a_running_event_loop(tmp_path):
    """State 5: asyncio.run cannot be called from a loop, and that is not a refusal."""
    import asyncio
    import warnings
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))

    async def ask():
        return engine.capabilities(live=True, provider=_Voices())

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        answer = asyncio.run(ask())
    _answered(answer)
    assert answer["live"] is False
    assert not [w for w in caught if "never awaited" in str(w.message)], (
        "a probe that was never attempted left an un-awaited coroutine behind")


def test_capabilities_answers_when_the_provider_cannot_be_resolved(tmp_path):
    """State 6: _provider() raises before any try existed."""
    engine = contract.Engine(state_path=str(tmp_path / "state.json"), provider_name="bogus")
    _answered(engine.capabilities(live=True))


def test_a_track_longer_than_the_published_limit_is_refused_whatever_sets_the_length(tmp_path):
    """The limit is on the track, not on the subtitle timeline.

    Measured on r37: three seconds of subtitles with total_ms 14460000 returned ok and
    wrote a 14460.000042 s file, longer than the manifest says cannot exist. The boundary
    is checked at the limit and one millisecond over, through the one function that owns
    it, because rendering four hours to prove a refusal is not a test anyone would run.
    """
    import pytest as _pytest
    from tts_engine.dub import MAX_TRACK_MS, check_track_length

    check_track_length(MAX_TRACK_MS, MAX_TRACK_MS, MAX_TRACK_MS, MAX_TRACK_MS)
    for args in ((MAX_TRACK_MS + 1, None, None), (0, MAX_TRACK_MS + 1, None),
                 (0, None, MAX_TRACK_MS + 1)):
        with _pytest.raises(ValueError) as caught:
            check_track_length(*args, MAX_TRACK_MS)
        assert "over the" in str(caught.value)

    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,000 --> 00:00:03,000\nhello there\n", encoding="utf-8")
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run({
        "job_id": "limit", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": str(src)}],
        "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}],
                    "total_ms": MAX_TRACK_MS + 60000},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert any("over the" in str(e.get("detail", "")) for e in result.get("errors", [])), result


def test_the_manifest_regenerates_identically_on_the_build_day_and_either_side(
        tmp_path, monkeypatch):
    """The manifest is a function of the package, not of the clock."""
    import datetime as dt
    import json
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(contract.__file__)))
    with open(os.path.join(root, "manifest.json"), encoding="utf-8") as fh:
        shipped = fh.read()

    # `build_identity` names the machine, so it is the one field that legitimately differs
    # between the archive and any box whose ffmpeg is not the one that packed it. It is
    # compared by shape in test_records instead; everything else here must be identical.
    def without_machine(doc):
        return json.dumps({k: v for k, v in doc.items() if k != "build_identity"},
                          indent=2, ensure_ascii=False) + "\n"

    shipped_rest = without_machine(json.loads(shipped))
    for day in (dt.date(2026, 12, 26), dt.date(2026, 12, 27), dt.date(2027, 6, 1)):
        class AnotherDay(dt.date):
            @classmethod
            def today(cls):
                return day

        monkeypatch.setattr(contract._dt, "date", AnotherDay)
        generated = contract.Engine(
            state_path=str(tmp_path / f"cold-{day}" / "state.json")).build_manifest()
        assert without_machine(generated) == shipped_rest, day


def test_every_measured_envelope_is_dated_by_the_artefact_it_cites(tmp_path):
    """`measured_at` is the date the measurement was taken, not the day of the build."""
    import json
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(contract.__file__)))
    with open(os.path.join(root, "measurements.json"), encoding="utf-8") as fh:
        measurements = json.load(fh)
    manifest = contract.Engine(
        state_path=str(tmp_path / "cold" / "state.json")).build_manifest()

    checked = []

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("sample_ref")
            if node.get("basis") == "measured" and ref:
                assert ref.startswith("file:measurements.json#artefacts."), ref
                key = ref.split("#artefacts.", 1)[1]
                recorded = measurements["artefacts"][key]["recorded_at"]
                assert node["measured_at"] == recorded, (key, node["measured_at"], recorded)
                checked.append(key)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(manifest)
    assert len(checked) >= 90, f"only {len(checked)} measured envelopes were checked"


def test_an_artefact_recorded_after_the_measurements_file_still_dates_its_own_envelope(
        tmp_path, monkeypatch):
    """The date comes from the artefact, not from the measurements file's headline date."""
    import copy
    import json
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(contract.__file__)))
    with open(os.path.join(root, "measurements.json"), encoding="utf-8") as fh:
        measurements = json.load(fh)
    # Two artefacts measured on different days: the anchor is the newest, so only the
    # derivation can keep the catalogue envelopes on the catalogue's own date.
    later = copy.deepcopy(measurements)
    later["measured_on"] = "2027-01-05"
    later["artefacts"]["resources-ram_mb-2026-12-26"]["recorded_at"] = "2027-01-05"
    monkeypatch.setattr(contract, "_MEASUREMENTS", later)
    assert contract._manifest_date() == "2027-01-05"
    manifest = contract.Engine(
        state_path=str(tmp_path / "cold" / "state.json")).build_manifest()

    dated = []

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("sample_ref")
            if node.get("basis") == "measured" and ref and "catalogue" in ref:
                dated.append(node["measured_at"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(manifest)
    assert dated, "no catalogue envelope was found"
    assert set(dated) == {"2026-12-26"}, set(dated)


def test_the_note_never_says_probed_when_nothing_probed(tmp_path):
    """A note that says the catalogue was probed on an answer that reports live false is a
    claim about a probe that did not happen."""
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    engine.capabilities(live=True, provider=_Voices())          # store a catalogue

    blocked = engine.capabilities(live=True, provider=_Refuses(OSError("network disabled")))
    assert blocked["live"] is False
    assert blocked["languages_note"] != "catalogue-probed", blocked["languages_note"]
    assert blocked["languages_note"] == "catalogue-cached"
    assert all(row["note"] != "catalogue-probed" for row in blocked["languages"])

    probed = engine.capabilities(live=True, provider=_Voices())
    assert probed["live"] is True
    assert probed["languages_note"] == "catalogue-probed"


def test_a_catalogue_row_without_an_id_does_not_raise(tmp_path):
    """A stored catalogue is a file on disk; a row missing its id is a bad file, not a crash."""
    import json
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"schema": 1, "engines": {"tts": {"catalog": [
        {"locale": "en-US", "gender": "Female", "provider": "edge"}]}}}), encoding="utf-8")
    answer = contract.Engine(state_path=str(path)).capabilities(
        live=True, provider=_Refuses(OSError("network disabled")))
    _answered(answer)
    assert answer["live"] is False


def test_the_pinned_date_is_the_latest_artefact_date(tmp_path):
    """PINNED_DATE is only a fallback; it must still agree with what was measured.

    Today every artefact is 2026-12-26, so a constant satisfies it and nothing would catch
    the next re-measurement leaving the policy envelopes on the old date.
    """
    import json
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(contract.__file__)))
    with open(os.path.join(root, "measurements.json"), encoding="utf-8") as fh:
        measurements = json.load(fh)
    dates = [artefact["recorded_at"] for artefact in measurements["artefacts"].values()
             if artefact.get("recorded_at")]
    assert dates
    # The anchor is derived, not literal: it is the newest measurement, so a re-measurement
    # moves it and a rebuild does not. PINNED_DATE is only the fallback for an unreadable
    # measurements file.
    assert contract._manifest_date() == max(dates), (contract._manifest_date(), max(dates))


def test_a_manifest_survives_measurements_with_no_catalogue_and_no_network(tmp_path, monkeypatch):
    """build_manifest returns a manifest; nothing on the app's path catches an exception."""
    import socket

    monkeypatch.setattr(contract, "read_measurements",
                        lambda: {"measured_on": "2026-12-26", "artefacts": {}})

    def no_dns(*args, **kwargs):
        raise OSError("network disabled by the conformance gate")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    monkeypatch.setattr(socket, "create_connection", no_dns)
    manifest = contract.Engine(state_path=str(tmp_path / "s.json")).build_manifest()
    # The counts say nothing was counted, and the record is still a manifest.
    assert manifest["voices"]["total"]["value"] == 0
    assert manifest["voices"]["total"]["basis"] == "policy"
    assert manifest["contract_version"] == "1.4"


def test_refresh_after_is_how_long_a_published_number_stays_usable(tmp_path):
    """refresh_after is the envelope window in calendar days, not the catalogue interval."""
    import datetime as dt

    declared = contract.Engine(
        state_path=str(tmp_path / "s.json")).capabilities(live=False)["refresh_after"]
    assert declared["unit"] == "days"
    assert declared["value"] == contract.ENVELOPE_DAYS

    manifest = contract.Engine(
        state_path=str(tmp_path / "cold" / "state.json")).build_manifest()
    spans = []

    def walk(node):
        if isinstance(node, dict):
            start, end = node.get("measured_at"), node.get("expires_at")
            if node.get("basis") in ("measured", "derived") and start and end:
                spans.append((dt.date.fromisoformat(end[:10])
                              - dt.date.fromisoformat(start[:10])).days)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(manifest)
    assert spans, "no envelope carried both a measured_at and an expires_at"
    assert set(spans) == {declared["value"]}, sorted(set(spans))


def test_every_error_code_the_source_emits_is_declared():
    """ERROR_CODES is the one place a reader looks; the source must not outrun it."""
    import re as _re
    root = os.path.dirname(os.path.dirname(os.path.abspath(contract.__file__)))
    emitted = set()
    for name in sorted(os.listdir(os.path.join(root, "tts_engine"))):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(root, "tts_engine", name), encoding="utf-8") as fh:
            emitted |= set(_re.findall(r'error\("([a-z_]+)"', fh.read()))
    undeclared = sorted(emitted - set(contract.ERROR_CODES))
    assert not undeclared, f"error codes emitted and not declared: {undeclared}"


def test_every_check_name_the_source_emits_is_declared():
    """The verification rule tells a caller to branch on checks; they must be declared."""
    import re as _re
    root = os.path.dirname(os.path.dirname(os.path.abspath(contract.__file__)))
    emitted = set()
    for name in ("verify.py", "contract.py"):
        with open(os.path.join(root, "tts_engine", name), encoding="utf-8") as fh:
            text = fh.read()
        for block in _re.findall(r'"checks": \[([^\]]*)\]', text):
            emitted |= set(_re.findall(r'"([a-z0-9_]+)"', block))
    declared = set(contract.CHECK_NAMES)
    families = [n.split("<")[0] for n in declared if "<" in n]
    undeclared = set()
    for token in emitted:
        if token in declared:
            continue
        if any(token.startswith(family) and token.endswith("ms") for family in families):
            continue
        undeclared.add(token)
    assert not undeclared, f"check names emitted and not declared: {sorted(undeclared)}"


def test_the_code_registry_holds_every_declared_vocabulary():
    """A vocabulary added to the engine is in the registry or visibly absent from it."""
    for name in ("NOTE_CODES", "CHECK_NAMES", "CANCELLATION_GRANULARITIES", "RUN_CODES",
                 "PROGRESS_STAGES"):
        declared = tuple(getattr(contract, name))
        assert any(declared == tuple(v) for v in contract.CODE_VOCABULARIES.values()), name
    for name, key in (("NOT_APPLICABLE", "not_applicable"), ("CODEC_ENTRIES", "codec"),
                      ("COST_CODEC_ENTRIES", "cost_codec")):
        values = set(getattr(contract, name).values())
        assert values <= set(contract.CODE_VOCABULARIES[key]), name
