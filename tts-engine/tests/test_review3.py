"""One test per finding of the third review: the paths that returned success
with the wrong audio, the two-runs-in-one-directory collision, cancellation and
unbounded subprocesses, packaging junk, and rate limiting.

Each of these fails on the tree as the reviewer found it, and passes after the
fix. Where a check could pass for the wrong reason (the pacing test, for one),
the test also shows the unfixed behaviour failing.
"""
import asyncio
import os
import re
import subprocess
import sys
import time
import zipfile

import numpy as np
import pytest

from tts_engine import audio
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

    async def synthesize(self, text, voice, out_path):
        await asyncio.sleep(self.delay)
        return await super().synthesize(text, voice, out_path)


@pytest.mark.parametrize("after_s", [1.2, 2.0])
def test_a_cancelled_run_comes_back_cancelled_and_never_verified(tmp_path, after_s):
    src = write_srt(tmp_path / "case", SRT_MANY)
    start = time.monotonic()
    with pytest.raises(RunCancelled) as err:
        dub(src, tmp_path / "out", Slow(), max_parallel=1,
            cancel=lambda: time.monotonic() - start > after_s)
    assert "cancelled" in str(err.value)
    out = tmp_path / "out"
    assert not os.path.exists(out / "report.json"), "a cancelled run wrote a report"
    assert not os.path.exists(out / "dub.mp3"), "a cancelled run produced audio"
    with pytest.raises(FileNotFoundError):
        verify_dir(str(out))
    # it stopped near the deadline instead of finishing the run
    assert time.monotonic() - start < after_s + 2.0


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
    src = write_srt(tmp_path / "case", SRT_MANY)
    start = time.monotonic()
    request = DubRequest(subtitles=src, out_dir=str(tmp_path / "out"),
                         languages=["ar"], provider="tone", allow_script_mismatch=True)
    result = asyncio.run(dub_async(request, Slow(),
                                   cancel=lambda: time.monotonic() - start > 1.0))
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
        assert not re.match(r"^_region_[a-z]\.py$", name), rel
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
    base = subprocess.run([sys.executable, str(copy / "tools" / "mutation_check.py"),
                           "--write-baseline"], capture_output=True, text=True, cwd=str(copy))
    assert base.returncode == 0, base.stderr[-2000:]
    evil = copy / ".cache" / "evil.sh"
    evil.parent.mkdir(parents=True, exist_ok=True)
    evil.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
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


def test_the_archive_holds_only_those_kinds_of_file(tmp_path):
    # The archive is built here, from this tree, so the test asks the same
    # question on any machine: does what we would ship hold only these kinds of
    # file? The rule it asks is the packer's own, from tools/archive_policy.py, so
    # this test cannot pass on a policy the packer does not apply.
    import zipfile

    built = tmp_path / "tts_engine_check.zip"
    with zipfile.ZipFile(built, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in archive_policy.walk_paths(ROOT):
            zf.write(os.path.join(ROOT, rel), os.path.join(os.path.basename(ROOT), rel))
    with zipfile.ZipFile(built) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
    assert names, "the archive is empty"
    offenders = archive_policy.check_paths(names)
    assert not offenders, f"the archive would hold files the policy refuses: {offenders}"
    for name in names:
        assert "__pycache__" not in name and "/.cache/" not in name, name
        assert "_region_" not in name, name