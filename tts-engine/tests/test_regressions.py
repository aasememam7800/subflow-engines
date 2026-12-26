"""One test per defect found by the independent review."""
import asyncio
import os
import subprocess
import sys
import json
import textwrap

import numpy as np
import pytest

from tts_engine import audio, cli, subtitles
from tts_engine.dub import DubOptions, NoUsableAudio, dub_file
from tts_engine.mux import mux_dub
from tts_engine.providers.tone import ToneProvider
from tts_engine.sync import (STATUS_FAILED, SyncOptions, overlap_ms,
                             plan_placement, retimed_cues)
from tts_engine.verify import find_onset, verify_dir
def fpath(report, key):
    return os.path.join(report["out_dir"], report["files"][key])


def make_video(path, seconds, with_audio=True):
    args = [audio.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi",
            "-i", f"testsrc2=size=320x240:rate=10:duration={seconds}"]
    if with_audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=24000:duration={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    args += ["-c:a", "aac"] if with_audio else ["-an"]
    args += ["-t", str(seconds), path]
    subprocess.run(args, check=True)


def run_dub(tmp_path, srt_text, provider=None, **kwargs):
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / "in.srt"
    src.write_text(srt_text, encoding="utf-8")
    opts = DubOptions(voice="tone-ar", out_dir=str(tmp_path / "out"), provider="tone",
                      allow_script_mismatch=True, **kwargs)
    return asyncio.run(dub_file(str(src), opts, provider or ToneProvider()))


SRT3 = """1
00:00:00,300 --> 00:00:02,000
first line

2
00:00:02,300 --> 00:00:04,000
second line

3
00:00:04,300 --> 00:00:06,000
third line
"""


# D1 -------------------------------------------------------------------------
@pytest.mark.parametrize("with_audio", [True, False])
def test_mux_keeps_the_whole_picture(tmp_path, with_audio):
    video = str(tmp_path / "v.mp4")
    make_video(video, 6, with_audio=with_audio)
    dub = str(tmp_path / "d.wav")
    audio.write_wav(dub, (np.sin(np.linspace(0, 3000, 48000)) * 6000).astype(np.int16))
    out = mux_dub(video, dub, str(tmp_path / "o.mp4"))
    assert audio.probe_duration_ms(out) >= 5900


def test_mux_replace_pads_short_dub_to_the_video(tmp_path):
    video = str(tmp_path / "v.mp4")
    make_video(video, 4)
    dub = str(tmp_path / "d.wav")
    audio.write_wav(dub, np.zeros(24000, dtype=np.int16))  # 1 s of silence
    out = mux_dub(video, dub, str(tmp_path / "o.mp4"))
    assert audio.probe_duration_ms(out) >= 3900
    assert audio.has_audio_stream(out)


# D2 -------------------------------------------------------------------------
class _FailsOnCue(ToneProvider):
    def __init__(self, bad):
        super().__init__()
        self.bad = bad

    async def synthesize(self, text, voice, out_path):
        if f"cue_{self.bad:04d}" in out_path:
            raise RuntimeError("simulated failure")
        return await super().synthesize(text, voice, out_path)


def test_failed_cue_keeps_its_line_and_fails_verification(tmp_path):
    report = run_dub(tmp_path, SRT3, provider=_FailsOnCue(2))
    assert report["totals"]["failed"] == 1
    retimed = subtitles.parse_subtitles(open(fpath(report, "srt"), encoding="utf-8").read())
    assert len(retimed) == 3
    assert retimed[1].text == "second line"
    assert retimed[1].start_ms == 2300 and retimed[1].end_ms == 4000
    result = verify_dir(str(tmp_path / "out"))
    assert result["ok"] is False
    assert any("failed to synthesize" in r for r in result["reasons"])


def test_every_cue_failing_is_a_failure_not_a_silent_success(tmp_path):
    class AllFail(ToneProvider):
        async def synthesize(self, text, voice, out_path):
            raise RuntimeError("down")

    # r2: a run in which every cue failed publishes nothing at all, so a good
    # previous set in that directory is never replaced by a silent track.
    with pytest.raises(NoUsableAudio) as caught:
        run_dub(tmp_path, SRT3, provider=AllFail())
    assert "3 of 3 cue(s) failed" in str(caught.value)
    published = os.listdir(str(tmp_path / "out")) if os.path.exists(str(tmp_path / "out")) else []
    assert published == [], f"a fully failed run published {published}"


def test_cli_exit_code_is_non_zero_when_a_cue_failed(tmp_path, monkeypatch):
    src = tmp_path / "in.srt"
    src.write_text(SRT3, encoding="utf-8")
    monkeypatch.setattr(cli, "get_provider", lambda name, **kw: _FailsOnCue(2))
    rc = cli.main(["dub", "--srt", str(src), "--voice", "tone-ar", "--provider", "tone",
                   "--out", str(tmp_path / "out"), "--verify", "--allow-script-mismatch"])
    assert rc == 1


# D3 -------------------------------------------------------------------------
def test_onset_search_ignores_a_gap_inside_the_previous_cue():
    active = np.zeros(700, dtype=bool)
    active[0:275] = True     # previous cue speech up to 2750 ms
    active[280:290] = True   # it resumes at 2800 ms after a word gap
    active[300:500] = True   # this cue starts at 3000 ms
    # without the floor the search locks onto the 2800 ms word gap
    assert find_onset(active, 3000, 10, floor_ms=0) == 2800
    # with the floor it finds the real start of this cue
    assert find_onset(active, 3000, 10, floor_ms=3000) == 3000


def test_onset_needs_more_than_one_loud_frame():
    active = np.zeros(200, dtype=bool)
    active[100] = True  # a click, not speech
    active[110:140] = True
    assert find_onset(active, 1100, 10, floor_ms=0) == 1100


# D4 -------------------------------------------------------------------------
def test_cp1256_subtitle_is_read_not_crashed(tmp_path):
    path = tmp_path / "ar.srt"
    text = "1\n00:00:00,500 --> 00:00:02,000\nأهلاً بيكم في البيت\n"
    path.write_bytes(text.encode("cp1256"))
    raw, encoding, warning = subtitles.read_subtitle_file(str(path))
    assert "أهلاً" in raw
    assert encoding == "cp1256" and warning
    cues = subtitles.parse_subtitles(raw)
    assert cues[0].text == "أهلاً بيكم في البيت"


def test_dub_accepts_a_cp1252_file(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "fr.srt"
    path.write_bytes("1\n00:00:00,500 --> 00:00:02,000\ncafé société\n".encode("cp1252"))
    opts = DubOptions(voice="tone-ar", out_dir=str(tmp_path / "out"), provider="tone",
                      allow_script_mismatch=True)
    report = asyncio.run(dub_file(str(path), opts, ToneProvider()))
    assert report["totals"]["spoken"] == 1
    assert any("cp1252" in w for w in report["warnings"])


# D5 -------------------------------------------------------------------------
def test_report_paths_are_relative_and_verify_works_from_elsewhere(tmp_path, monkeypatch):
    import shutil
    report = run_dub(tmp_path, SRT3)
    with open(os.path.join(report["out_dir"], "report.json"), encoding="utf-8") as fh:
        stored = json.load(fh)
    for path in stored["files"].values():
        assert not os.path.isabs(path)
    monkeypatch.chdir("/")
    result = verify_dir(str(tmp_path / "out"))
    assert result["ok"], result
    # a copied run must measure its own audio, not the original directory
    copy = tmp_path / "copy"
    shutil.copytree(tmp_path / "out", copy)
    audio.write_wav(str(tmp_path / "out" / "dub.wav"), np.zeros(24000, dtype=np.int16))
    copied = verify_dir(str(copy))
    assert copied["ok"], copied


# D6 -------------------------------------------------------------------------
def test_repeated_cue_numbers_do_not_share_audio(tmp_path):
    srt = ("1\n00:00:00,300 --> 00:00:02,000\nalpha line\n\n"
           "1\n00:00:02,400 --> 00:00:04,000\nbeta line which is longer\n")
    report = run_dub(tmp_path, srt)
    assert [c["text"] for c in report["cues"]] == ["alpha line", "beta line which is longer"]
    assert report["cues"][0]["natural_ms"] != report["cues"][1]["natural_ms"]
    retimed = subtitles.parse_subtitles(open(fpath(report, "srt"), encoding="utf-8").read())
    assert [c.text for c in retimed] == ["alpha line", "beta line which is longer"]


# D7 -------------------------------------------------------------------------
def test_drop_clips_removes_the_work_directory(tmp_path):
    report = run_dub(tmp_path, SRT3, keep_clips=False)
    assert not os.path.exists(os.path.join(os.path.dirname(fpath(report, "wav")), "clips"))


def test_min_gap_reaches_the_retimed_subtitles(tmp_path):
    report = run_dub(tmp_path, SRT3, sync=SyncOptions(min_gap_ms=300))
    retimed = subtitles.parse_subtitles(open(fpath(report, "srt"), encoding="utf-8").read())
    for a, b in zip(retimed, retimed[1:]):
        assert b.start_ms - a.end_ms >= 299


def test_overlap_milliseconds_are_measured():
    cues = [type("C", (), {"index": 1, "start_ms": 0, "end_ms": 3000, "text": "a", "duration_ms": 3000})(),
            type("C", (), {"index": 2, "start_ms": 1000, "end_ms": 4000, "text": "b", "duration_ms": 3000})()]
    plans = plan_placement(cues, {1: 3000, 2: 3000}, options=SyncOptions(max_speed=1.0))
    assert overlap_ms(plans) > 0


# D8 -------------------------------------------------------------------------
@pytest.mark.parametrize("kwargs", [
    {"max_speed": 6.0},
    {"max_speed": 0.5},
    {"min_gap_ms": -5},
    {"start_mode": "middle"},
    {"overflow_policy": "ignore"},
])
def test_impossible_options_are_rejected(kwargs):
    with pytest.raises(ValueError):
        SyncOptions(**kwargs).validate()


def test_total_shorter_than_the_subtitles_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        run_dub(tmp_path, SRT3, total_ms=2000)


# D9 -------------------------------------------------------------------------
MEMORY_SCRIPT = textwrap.dedent("""
    import asyncio, os, sys, tempfile
    sys.path.insert(0, %r)
    from tts_engine.dub import DubOptions, dub_file
    from tts_engine.providers.tone import ToneProvider
    from tts_engine.mem import peak_rss_kb

    def srt(n, dur_ms=6000):
        out = []
        for i in range(n):
            start = i * dur_ms
            out.append(f"{i+1}\\n{fmt(start)} --> {fmt(start+dur_ms-100)}\\nline number {i}\\n")
        return "\\n".join(out)

    def fmt(ms):
        h, r = divmod(ms, 3600000); m, r = divmod(r, 60000); s, x = divmod(r, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{x:03d}"

    d = tempfile.mkdtemp()
    src = os.path.join(d, "in.srt")
    # This script runs as a subprocess, and the SRT it writes is ASCII, so it would
    # survive a cp1252 default today. Named anyway: "safe because the fixture is
    # ASCII" is a property of the fixture, not of the call.
    open(src, "w", encoding="utf-8").write(srt(100))   # 10 minutes
    opts = DubOptions(voice="tone-ar", out_dir=os.path.join(d, "out"), provider="tone",
                      fmt="wav", keep_clips=False, max_parallel=1, allow_script_mismatch=True)
    asyncio.run(dub_file(src, opts, ToneProvider()))
    try:
        print(peak_rss_kb())
    except RuntimeError as exc:      # the measurement is not available here
        print(f"mem_unavailable: {exc}")
""")


def test_ten_minute_dub_stays_inside_a_small_memory_budget(request):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proc = subprocess.run([sys.executable, "-c", MEMORY_SCRIPT % root],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    last = proc.stdout.strip().splitlines()[-1]
    if last.startswith("mem_unavailable"):
        # a named limit, not a number: the budget cannot be checked on this machine
        # and the run says so rather than failing as if it had measured something
        pytest.skip(last)
    peak_kb = int(last)
    request.config._memory_budget_lines.append(
        f"{request.node.name}: peak {peak_kb} kB against a 120000 kB budget")
    # a floor as well as a ceiling: a measurement that returns zero is not a small
    # measurement, it is no measurement, and a one-sided budget cannot tell them apart
    assert peak_kb > 5_000, f"peak RSS {peak_kb} kB is not a plausible measurement"
    assert peak_kb < 120_000, f"peak RSS {peak_kb} kB for a 10 minute track"


def test_a_platform_without_proc_refuses_by_name(monkeypatch):
    """No /proc, no number: the function refuses instead of reporting the parent's peak.

    The fallback it used to have returned ru_maxrss, which survives fork and exec, so
    on a POSIX without /proc the figure was the parent's - 419108 kB under a 400 MB
    parent. A named refusal is a limit a reader can see.
    """
    if os.name == "nt":
        pytest.skip("the Windows path uses GetProcessMemoryInfo and does not read /proc")
    import builtins

    from tts_engine import mem

    real_open = builtins.open

    def denied(file, *args, **kwargs):
        if str(file) == "/proc/self/status":
            raise OSError(2, "No such file or directory")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", denied)
    with pytest.raises(RuntimeError) as caught:
        mem.peak_rss_kb()
    message = str(caught.value)
    assert "mem_unavailable" in message, message
    assert "parent's peak" in message, message


def test_the_memory_measurement_is_about_this_process_not_its_parent():
    """A child must report itself, not the parent it was forked from.

    ru_maxrss survives fork and exec, so the child of a large parent reports the
    parent's peak. Before this was fixed the evidence pair was 45820 kB from a small
    parent against 235180 kB under a 220 MB one, and two different budget tests
    inside a single run agreed to the kilobyte because both were reporting the
    runner's floor. VmHWM belongs to the current address space and starts again
    after exec, which is what this holds in place.
    """
    # No skip. On a platform where a peak belonging to this process cannot be
    # measured the function refuses by name, and this test must go red and say so
    # rather than report the claim as unproven in the same colour as proved.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import sys; sys.path.insert(0, sys.argv[1]);"
            "from tts_engine.mem import peak_rss_kb; print(peak_rss_kb())")

    def child_kb():
        done = subprocess.run([sys.executable, "-c", code, root],
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, (
            "the child could not measure a peak belonging to this process:\n"
            + done.stderr[-2000:])
        return int(done.stdout.strip())

    small = child_kb()
    ballast = bytearray(200 * 1024 * 1024)      # hold 200 MB in the parent
    for offset in range(0, len(ballast), 4096):
        ballast[offset] = 1
    big = child_kb()
    assert abs(big - small) < 20_000, (
        f"the child of a 200 MB parent reported {big} kB against {small} kB from a "
        f"small parent: the measurement is reading the parent's peak, not this process")


# D10 ------------------------------------------------------------------------
def test_missing_ffmpeg_names_the_right_setting(monkeypatch, tmp_path):
    monkeypatch.setenv("TTS_FFMPEG", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError, match="TTS_FFMPEG"):
        audio.ffmpeg_bin()


def test_ffmpeg_on_path_is_preferred_over_the_bundled_build(monkeypatch):
    monkeypatch.delenv("TTS_FFMPEG", raising=False)
    monkeypatch.setattr(audio.shutil, "which", lambda name: "/usr/bin/" + name)
    assert audio.ffmpeg_bin() == "/usr/bin/ffmpeg"


def test_cli_survives_a_legacy_console_code_page(tmp_path):
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    proc = subprocess.run([sys.executable, "-m", "tts_engine", "voices", "--provider", "tone"],
                          capture_output=True, text=True, env=env, cwd=os.getcwd())
    assert proc.returncode == 0, proc.stderr[-800:]


# minors ---------------------------------------------------------------------
def test_two_cues_at_the_same_instant_are_separated_not_shrunk(tmp_path):
    srt = ("1\n00:00:00,000 --> 00:00:03,000\nfirst line here\n\n"
           "2\n00:00:00,000 --> 00:00:03,000\nsecond line here\n")
    report = run_dub(tmp_path, srt)
    assert report["totals"]["cues"] == 2
    retimed = subtitles.parse_subtitles(open(fpath(report, "srt"), encoding="utf-8").read())
    assert all(c.end_ms > c.start_ms + 50 for c in retimed)
    result = verify_dir(str(tmp_path / "out"))
    assert result["ok"], result


def test_shift_budget_is_capped_for_the_whole_file():
    cues = [type("C", (), {"index": i + 1, "start_ms": i * 2000, "end_ms": i * 2000 + 2000,
                           "text": "x", "duration_ms": 2000})() for i in range(4)]
    plans = plan_placement(cues, {1: 3000, 2: 3000, 3: 3000, 4: 3000},
                           options=SyncOptions(max_speed=1.0, overflow_policy="shift",
                                               max_shift_ms=1500))
    assert max(p.shift_ms for p in plans) <= 1500
    assert plans[-1].overflow_ms > 0  # once the budget is spent the rest is reported


# probe p9 ------------------------------------------------------------------
def test_verify_tolerates_a_small_shift_and_rejects_a_large_one(tmp_path):
    report = run_dub(tmp_path, SRT3)
    wav = os.path.join(report["out_dir"], report["files"]["wav"])
    clean = audio.decode_pcm(wav)
    for shift_ms, expected_ok in ((40, True), (200, False)):
        # Shift the speech inside the same length: a wav is sample-exact, so a file
        # that grew would fail on length rather than on placement, and this test is
        # about the placement tolerance.
        pad = int(audio.SR * shift_ms / 1000)
        shifted = np.concatenate([np.zeros(pad, dtype=np.int16), clean])[:len(clean)]
        audio.write_wav(wav, shifted)
        result = verify_dir(report["out_dir"])
        assert result["ok"] is expected_ok, (shift_ms, result["reasons"])
    audio.write_wav(wav, clean)


# probe p13 -----------------------------------------------------------------
def test_parallel_synthesis_respects_max_parallel(tmp_path):
    import asyncio as _asyncio

    class CountingProvider(ToneProvider):
        def __init__(self):
            super().__init__()
            self.active = 0
            self.peak = 0

        async def synthesize(self, text, voice, out_path):
            self.active += 1
            self.peak = max(self.peak, self.active)
            await _asyncio.sleep(0.05)
            try:
                return await super().synthesize(text, voice, out_path)
            finally:
                self.active -= 1

    provider = CountingProvider()
    run_dub(tmp_path, SRT3, provider=provider, max_parallel=2)
    assert provider.peak == 2


# probe p3 ------------------------------------------------------------------
def test_mp3_and_wav_carry_the_same_audio(tmp_path):
    report = run_dub(tmp_path, SRT3)
    wav = audio.decode_pcm(os.path.join(report["out_dir"], report["files"]["wav"]))
    mp3 = audio.decode_pcm(os.path.join(report["out_dir"], report["files"]["mp3"]))
    assert abs(len(wav) - len(mp3)) < audio.SR * 0.06
    assert abs(audio.rms_dbfs(wav) - audio.rms_dbfs(mp3)) < 0.5


def test_the_explicit_override_beats_the_path(monkeypatch, tmp_path):
    """The order the docstring states, and the reason an integrator sets the variable.

    An explicit TTS_FFMPEG must beat an ambient PATH: otherwise a machine carrying an
    old ffmpeg silently wins over the binary the app shipped, and the failure appears
    on a user's machine rather than in the integrator's test.
    """
    mine = tmp_path / "ffmpeg"
    mine.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    monkeypatch.setenv("TTS_FFMPEG", str(mine))
    monkeypatch.setattr(audio.shutil, "which", lambda name: "/usr/bin/" + name)
    assert audio.ffmpeg_bin() == str(mine)
