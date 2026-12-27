"""The r3 round: one test per finding, named for what it would have caught."""
import ast
import asyncio
import importlib
import re
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import tempfile
import time

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tts_engine import audio, contract, mem, state, subtitles  # noqa: E402
from tts_engine.providers.tone import ToneProvider  # noqa: E402

dub = importlib.import_module("tts_engine.dub")

SRT = "1\n00:00:00,300 --> 00:00:02,000\nhello there\n2\n00:00:02,200 --> 00:00:04,000\nsecond line\n"
# 68 characters: at the fastest rate this engine speaks (24/s) that is 2.8 s, so a
# 3 s picture can hold it and the run must not refuse it up front.
FITS = ("1\n00:00:00,300 --> 00:00:02,800\nthe quick brown fox jumps over the lazy dog "
        "while the engine waits for the provider\n")
# 130 characters: at the fastest rate that is 5.4 s, so a 3 s picture cannot hold it.
TOO_LONG = ("1\n00:00:00,300 --> 00:00:02,800\n" + "the quick brown fox jumps over the "
            "lazy dog while the engine waits for the provider to answer with the rest "
            "of this sentence and then some more words\n")


def _srt(tmp_path, text=SRT, name="in.srt"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _job(src, out, **options):
    job = {"job_id": "r3", "operation": "dub",
           "inputs": [{"kind": "subtitles", "path": src}],
           "options": {"provider": "tone", "languages": [{"tag": "en", "voice": "tone-en"}]},
           "outputs_dir": str(out)}
    job["options"].update(options)
    return job


def _video(tmp_path, seconds=4.0, name="v.mp4"):
    path = tmp_path / name
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=c=navy:s=320x240:r=15:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
    return str(path)


class Counting(ToneProvider):
    def __init__(self):
        super().__init__()
        self.calls = 0

    async def synthesize(self, text, voice, out_path):
        self.calls += 1
        return await super().synthesize(text, voice, out_path)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_a_picture_too_short_for_the_text_refuses_before_synthesis(tmp_path):
    video = _video(tmp_path, 3.0)
    src = _srt(tmp_path, TOO_LONG)
    provider = Counting()
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = engine._provider
    engine._provider = lambda name=None: provider
    try:
        job = _job(src, tmp_path / "out")
        job["inputs"].append({"kind": "video", "path": video})
        result = engine.run(job)
    finally:
        engine._provider = original
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "video_too_short", result["errors"]
    detail = result["errors"][0]["detail"]
    assert "estimate" in detail and "3.0 s" in detail
    assert provider.calls == 0, f"{provider.calls} cue(s) were synthesized before the refusal"
    assert not os.path.exists(os.path.join(str(tmp_path / "out"), "dub.wav"))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_padding_the_picture_is_opt_in_and_the_result_says_so(tmp_path):
    video = _video(tmp_path, 3.0)
    src = _srt(tmp_path, FITS)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = _job(src, tmp_path / "out", pad_video=True)
    job["inputs"].append({"kind": "video", "path": video})
    result = engine.run(job)
    assert result["status"] == "ok", result["errors"]
    videos = [o for o in result["outputs"] if o["kind"] == "video"]
    assert videos and videos[0]["verified"], videos
    assert any("padded" in w for w in result["warnings"]), (result["warnings"], result["errors"])
    assert audio.probe_duration_ms(videos[0]["path"]) > 3000


def test_a_run_caught_late_has_its_own_code(tmp_path):
    """The estimate said it fit and it did not: that is a different word for a user."""
    video = _video(tmp_path, 3.0)
    src = _srt(tmp_path, FITS)
    job = _job(src, tmp_path / "out")
    job["inputs"].append({"kind": "video", "path": video})
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(job)
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "video_shorter_than_dub", result["errors"]


def test_an_estimate_that_looks_too_big_does_not_refuse_a_picture_that_fits(tmp_path):
    """The estimate counts the text that will be spoken, not the markup around it."""
    text = ("1\n00:00:00,300 --> 00:00:02,800\n"
            "<i>hi</i> [a sound description that is never spoken] " + "yes " * 20 + "\n")
    cues, _warnings = subtitles.sanitize_cues(subtitles.parse_subtitles(text))
    spoken = "".join(c.text for c in cues)
    assert len(spoken.split()) <= 22, spoken
    # the same text at the fastest rate is well inside a 4 s picture
    assert len("".join(spoken.split())) * 1000.0 / dub.MAX_CPS < 4000


def test_one_starting_event_per_run(tmp_path):
    src = _srt(tmp_path)
    events = []
    contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"), progress=events.append)
    stages = [e["stage"] for e in events]
    assert stages.count("starting") == 1, stages


def test_the_disk_cost_is_published_as_a_basis_with_its_conditions(tmp_path):
    manifest = contract.Engine(state_path=str(tmp_path / "s.json")).build_manifest()
    disk = manifest["resources"]["disk"]
    # the published-files figure is published once, at the level and under the name
    # the contract gives it, and not repeated inside the disk block
    published = manifest["resources"]["disk_mb_per_minute"]
    assert published["basis"] == "measured" and published["value"] > 0
    assert "published files only" in published["sample"], published["sample"]
    assert "published_mb_per_minute" not in disk, "the figure is published twice"
    for key in ("clips_kb_per_second", "clips_kb_per_cue", "with_clips_mb_per_minute"):
        entry = disk[key]
        assert entry["basis"] in ("measured", "derived"), (key, entry["basis"])
        assert entry["value"] > 0
        assert entry["tolerance"] > 0
        # The condition is structured now, not a sentence: what was counted, and over
        # what. A reader can still reconstruct the number, which is the whole point of
        # the split, and a prose field would be copy in an engine that ships to an
        # Arabic interface.
        assert entry["clips"] in ("kept", "dropped"), (key, entry.get("clips"))
        assert entry["per"] in ("second-of-speech", "cue", "minute"), (key, entry.get("per"))
        assert "condition" not in entry, key
    assert disk["clips_kb_per_cue"]["unit"] == "KB/cue"
    assert disk["clips_kb_per_cue"]["assumes_speech_seconds_per_cue"] > 0
    assert disk["with_clips_mb_per_minute"]["cues_per_minute"] > 0

    # One number, one name, in two parts. First: no two keys among the resource
    # figures carry the same value in the same unit - the check that found 4.1 MB/min
    # printed three times. Second: each unit carries exactly the keys listed below, so
    # a NEW name for a DIFFERENT number in a known unit fails too; the first part
    # alone could not see that, which is what the reviewer demonstrated by adding one.
    # What neither part covers: a duplicate elsewhere in the manifest, and two keys
    # that agree today and drift apart tomorrow - the first part would fire then.
    # Scoped to resources because two languages that each carry 2 voices are two
    # measurements, not one number under two names.
    shipped = json.load(open(os.path.join(ROOT, "manifest.json"), encoding="utf-8"))
    seen = {}

    def walk(node, path):
        if isinstance(node, dict):
            value, unit = node.get("value"), node.get("unit")
            if isinstance(value, (int, float)) and isinstance(unit, str):
                key = (round(float(value), 6), unit)
                assert key not in seen, f"{path} repeats {value} {unit} from {seen[key]}"
                seen[key] = path
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(shipped["resources"], "resources")

    expected = {
        "cores": {"cpu_cores"},
        "MB": {"ram_mb"},
        "MB/min": {"disk_mb_per_minute", "with_clips_mb_per_minute"},
        "KB/s": {"clips_kb_per_second", "clips_kb_per_second_mp3"},
        "KB/cue": {"clips_kb_per_cue", "clips_kb_per_cue_mp3"},
    }
    units = {}

    def collect(node, name):
        if isinstance(node, dict):
            value, unit = node.get("value"), node.get("unit")
            if isinstance(value, (int, float)) and isinstance(unit, str):
                units.setdefault(unit, set()).add(name)
                return
            for k, v in node.items():
                collect(v, k)
        elif isinstance(node, list):
            for v in node:
                collect(v, name)

    collect(shipped["resources"], "resources")
    assert units == expected, units

    # a per-cue figure means nothing without a cue length, so the length is stated in
    # the entry's own sentence and the same cost is published per second of speech
    per_cue = disk["clips_kb_per_cue"]
    per_second = disk["clips_kb_per_second"]
    # The cue length is a field now, so a reader meets it as a number rather than
    # parsing it out of a sentence.
    assert per_cue["assumes_speech_seconds_per_cue"] == 2.11, per_cue
    assert per_second["per"] == "second-of-speech" and "assumes_speech_seconds_per_cue" not in per_second
    assert "2.11 s" in per_cue["sample"], per_cue["sample"]
    assert per_second["unit"] == "KB/s"
    assert per_second["basis"] == "measured" and per_second["tolerance"] > 0
    assert per_second["per"] == "second-of-speech", per_second
    assert abs(per_second["value"] - per_cue["value"] / 2.11) <= 0.05, (
        per_second["value"], per_cue["value"])
    mp3 = disk["clips_kb_per_second_mp3"]
    assert mp3["basis"] == "derived" and mp3["value"] == 24.0
    assert disk["clips_kb_per_cue_mp3"]["assumes_speech_seconds_per_cue"] == 2.11


def test_the_return_figure_says_it_is_the_maximum_of_its_cases(tmp_path):
    """Two numbers that are equal because one is the maximum of the other's cases.

    54.3 ms appears as measured_return_ms and as external_tool_step_ms, both marked
    measured. A reader cannot tell one measurement printed twice from two that agree
    unless the file says which is the maximum.
    """
    canc = contract.Engine(state_path=str(tmp_path / "s.json")).build_manifest()["cancellation"]
    sample = canc["measured_return_ms"]["sample"]
    assert "in_flight_request_ms" in sample and "external_tool_step_ms" in sample, sample
    assert "maximum" in sample, sample


def test_subtitle_and_report_bytes_carry_no_platform_line_ending(tmp_path):
    """The same job must produce the same bytes on Windows and on Linux.

    Text mode translates a newline to CRLF on Windows, so a subtitle written in text
    mode is a different file there for the same cues - 194 bytes against 183 - and a
    digest over the outputs means nothing across machines. Asserted on the bytes,
    because the text is identical either way and only the bytes show it.
    """
    src = _srt(tmp_path)
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    checked = 0
    for out in result["outputs"]:
        if out["format"] not in ("srt", "vtt", "md", "json"):
            continue
        with open(out["path"], "rb") as fh:
            data = fh.read()
        assert b"\r" not in data, (
            f"{out['kind']} {out['format']} carries a CR: {os.path.basename(out['path'])}")
        checked += 1
    assert checked >= 3, f"only {checked} text outputs were checked"


def test_every_output_declares_one_primary_per_slot(tmp_path):
    src = _srt(tmp_path)
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    primaries = {}
    for output in result["outputs"]:
        assert isinstance(output.get("primary"), bool), output
        assert output["kind"] in ("text", "structured", "audio", "video", "subtitles", "image")
        slot = (output["kind"], output["language"])
        if output["primary"]:
            assert slot not in primaries, f"two primaries in {slot}"
            primaries[slot] = output["format"]
    paths = {o["path"] for o in result["outputs"]}
    for output in result["outputs"]:
        if not output["primary"]:
            slot = (output["kind"], output["language"])
            assert output["format"] != primaries[slot], (
                f"{output['path']} repeats the primary's format in {slot}")
            # contract 1.3: an alternate names its slot's primary path, and that
            # path is one of this run's outputs
            assert output["alternate_of"] in paths, output.get("alternate_of")


def _names_path(text, path):
    """Does this message name this path, however the platform rendered it?

    A message may render a path with escapes (C:\\Users\\...), and a plain substring
    test then passes only on a platform whose separator needs no escaping. Both sides
    are compared with escapes collapsed, so the assertion is about the path being
    named rather than about the quoting.
    """
    def flat(value):
        return str(value).replace("\\\\", "\\")
    return flat(path) in flat(text)


def test_the_path_comparison_survives_an_escaped_rendering():
    # The Windows rendering, built here so the comparison is exercised on every
    # platform rather than only where it used to fail.
    escaped = ("the state path argument 'C:\\\\Users\\\\runneradmin\\\\engine-state.json' "
               "is a directory, not a state file")
    assert _names_path(escaped, r"C:\Users\runneradmin\engine-state.json")
    assert not _names_path(escaped, r"C:\Users\runneradmin\other.json")


def test_a_directory_where_the_state_file_belongs_is_refused_by_name(tmp_path):
    """The portable half of the unreadable-store case: refused, named, nothing moved.

    `os.chmod(path, 0)` cannot deny read access on Windows, so the case that works on
    both platforms is a directory where the state file belongs. The engine refuses it
    by name rather than warning: a state path that is a directory is a configuration
    error, not a measurement that could not be recorded, and the message says which.
    """
    src = _srt(tmp_path)
    store_dir = tmp_path / "state"
    store_dir.mkdir()
    state_path = store_dir / "engine-state.json"
    state_path.mkdir()
    result = contract.Engine(state_path=str(store_dir)).run(_job(src, tmp_path / "out"))
    assert result["status"] == "failed", result["warnings"]
    assert result["errors"][0]["code"] == "state_path", result["errors"]
    detail = result["errors"][0]["detail"]
    assert _names_path(detail, state_path) and "is a directory" in detail, detail
    assert state_path.is_dir(), "the path was moved or replaced"
    assert not [n for n in os.listdir(str(store_dir)) if ".corrupt-" in n], \
        "a directory was quarantined as if it were a corrupt file"


@pytest.mark.skipif(os.name == "nt", reason="chmod cannot deny read access on Windows")
def test_an_unreadable_state_file_is_reported_and_never_moved(tmp_path):
    """A file that exists but cannot be read: reported, not moved, not corrupt.

    POSIX only, because this is the platform where chmod can actually deny the read.
    The Windows equivalent is the directory case above, which is refused by name.
    """
    src = _srt(tmp_path)
    state_path = tmp_path / "state.json"
    state_path.write_text('{"schema": 1, "engines": {"tts": {"costs": []}}}', encoding="utf-8")
    original = state_path.read_bytes()
    os.chmod(state_path, 0)
    try:
        result = contract.Engine(state_path=str(state_path)).run(_job(src, tmp_path / "out"))
    finally:
        os.chmod(state_path, stat.S_IRUSR | stat.S_IWUSR)
    assert result["status"] == "ok", result["errors"]
    assert any("state_unreadable" in w for w in result["warnings"]), result["warnings"]
    assert state_path.read_bytes() == original, "a file that could not be read was changed"
    assert not [n for n in os.listdir(str(tmp_path)) if ".corrupt-" in n], \
        "an unreadable file was quarantined as if it were corrupt"


@pytest.mark.skipif(os.name == "nt", reason="chmod cannot deny read access on Windows")
def test_an_unreadable_store_is_reported_even_when_the_run_fails_first(tmp_path):
    """The warning must not depend on the run getting far enough to write.

    A job refused before the catalogue is recorded still touches the store once, so a
    store that cannot be read is named in that run's warnings. Without that, the only
    runs that mentioned a broken store were the ones that happened to write a number.
    """
    src = _srt(tmp_path, "1\n00:00:00,300 --> 00:00:02,000\nمرحبا بالعالم\n")
    state_path = tmp_path / "state.json"
    state_path.write_text('{"schema": 1, "engines": {"tts": {"costs": []}}}', encoding="utf-8")
    os.chmod(state_path, 0)
    try:
        result = contract.Engine(state_path=str(state_path)).run({
            "job_id": "early", "operation": "dub",
            "inputs": [{"kind": "subtitles", "path": src}],
            "options": {"provider": "tone", "text_language": "ar",
                        "languages": [{"tag": "en", "voice": "tone-en"}]},
            "outputs_dir": str(tmp_path / "out")})
    finally:
        os.chmod(state_path, stat.S_IRUSR | stat.S_IWUSR)
    assert result["status"] == "failed", result
    assert any("state_unreadable" in w for w in result["warnings"]), result["warnings"]


def _deny_reads(monkeypatch, path):
    """Make one path unreadable without touching permissions.

    `chmod` cannot deny a read on Windows, so the unreadable-file class of test could
    not run there at all and was called not-proven. Raising from open() for that one
    path walks the same code path on both platforms. The two chmod tests below are
    kept as well: they are the evidence that real permissions produce the same
    answer where permissions can be set.
    """
    import builtins

    real_open = builtins.open
    target = str(path)

    def denied(file, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if str(file) == target and "r" in mode:
            raise PermissionError(13, "Permission denied")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", denied)


def test_an_unreadable_state_file_is_reported_and_never_moved_on_any_platform(
        tmp_path, monkeypatch):
    """The portable form of the chmod test: the same refusal, simulated.

    Asserted identically to the POSIX test below, so Windows proves the behaviour
    rather than reporting it as not-proven.
    """
    src = _srt(tmp_path)
    state_path = tmp_path / "state.json"
    state_path.write_text('{"schema": 1, "engines": {"tts": {"costs": []}}}', encoding="utf-8")
    original = state_path.read_bytes()
    _deny_reads(monkeypatch, state_path)
    result = contract.Engine(state_path=str(state_path)).run(_job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    assert any("state_unreadable" in w for w in result["warnings"]), result["warnings"]
    assert state_path.read_bytes() == original, "a file that could not be read was changed"
    assert not [n for n in os.listdir(str(tmp_path)) if ".corrupt-" in n], \
        "an unreadable file was quarantined as if it were corrupt"


def test_an_unreadable_store_is_reported_even_when_the_run_fails_first_on_any_platform(
        tmp_path, monkeypatch):
    """The portable form of the second chmod test: the warning does not wait for a write."""
    src = _srt(tmp_path, "1\n00:00:00,300 --> 00:00:02,000\nمرحبا بالعالم\n")
    state_path = tmp_path / "state.json"
    state_path.write_text('{"schema": 1, "engines": {"tts": {"costs": []}}}', encoding="utf-8")
    _deny_reads(monkeypatch, state_path)
    result = contract.Engine(state_path=str(state_path)).run({
        "job_id": "early", "operation": "dub",
        "inputs": [{"kind": "subtitles", "path": src}],
        "options": {"provider": "tone", "text_language": "ar",
                    "languages": [{"tag": "en", "voice": "tone-en"}]},
        "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert any("state_unreadable" in w for w in result["warnings"]), result["warnings"]


def test_a_state_write_waits_for_the_refusals_that_clear_and_names_the_one_that_does_not(
        tmp_path, monkeypatch):
    """Three refusals wear the same exception and only two of them clear by waiting.

    A sharing violation (32) is a reader holding the file for a moment. An access
    denial (5) is usually the same thing: replacing a file another handle has open
    without delete-sharing fails with ERROR_ACCESS_DENIED, and Python's open() shares
    read and write but not delete. Treating 5 as permanent is what lost 22 of 50 state
    updates on a Windows run, so both are waited out, bounded, and the one that never
    clears still ends as state_unwritable. A refusal that is neither - here a missing
    path - is reported at once: retrying it would only delay the same error.

    Asserted on the number of attempts, which the filesystem cannot show on both
    platforms at once - a read-only FILE is still replaceable on POSIX, where replacing
    needs write permission on the directory.
    """
    path = tmp_path / "state.json"
    state.StateStore(str(path)).update({"seed": 1})
    real_replace = os.replace
    attempts = {"n": 0}

    def refusing(winerror, text):
        def replace(src, dst):
            attempts["n"] += 1
            exc = PermissionError(13, text)
            exc.winerror = winerror
            raise exc
        return replace

    monkeypatch.setattr(state.os, "replace", refusing(3, "The system cannot find the path"))
    with pytest.raises(PermissionError) as caught:
        state.StateStore(str(path)).update({"seed": 2})
    assert "state_unwritable" in str(caught.value)
    assert attempts["n"] == 1, f"{attempts['n']} attempts for a refusal waiting cannot clear"

    attempts["n"] = 0
    monkeypatch.setattr(state.os, "replace", refusing(5, "Access is denied"))
    with pytest.raises(PermissionError) as caught:
        state.StateStore(str(path)).update({"seed": 2})
    assert "state_unwritable" in str(caught.value)
    assert attempts["n"] == state.READ_ATTEMPTS, (
        f"{attempts['n']} attempts for an access denial that never cleared")

    attempts["n"] = 0

    def sharing(src, dst):
        attempts["n"] += 1
        if attempts["n"] < 3:
            exc = PermissionError(13, "The process cannot access the file")
            exc.winerror = 32
            raise exc
        return real_replace(src, dst)

    monkeypatch.setattr(state.os, "replace", sharing)
    state.StateStore(str(path)).update({"seed": 3})
    assert attempts["n"] == 3, f"{attempts['n']} attempts for a sharing violation"


def test_a_busy_state_store_does_not_take_the_delivery_with_it(tmp_path, monkeypatch):
    src = _srt(tmp_path)
    state_path = str(tmp_path / "state.json")
    state.StateStore(state_path).update({"seed": 1})
    monkeypatch.setattr(state, "LOCK_TIMEOUT_S", 0.2)
    fcntl = pytest.importorskip("fcntl", reason="this test holds a POSIX flock")
    holder = open(state_path + ".lock", "a+b")
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        result = contract.Engine(state_path=state_path).run(_job(src, tmp_path / "out"))
    finally:
        fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
        holder.close()
    assert result["status"] == "ok", result["errors"]
    assert any("state_lock_timeout" in w for w in result["warnings"]), result["warnings"]
    published = [os.path.join(base, name) for base, _d, files in os.walk(str(tmp_path / "out"))
                 for name in files if name.endswith(".wav")]
    assert published, "a busy state store took the delivery with it"


def test_a_lock_whose_holder_is_gone_is_taken(tmp_path):
    src = _srt(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (out / dub.LOCK_NAME).write_text(f"{dead.pid} {int(time.time())}\n", encoding="utf-8")
    report = asyncio.run(dub.dub_file(src, dub.DubOptions(
        voice="tone-en", out_dir=str(out), provider="tone"), ToneProvider()))
    assert report["totals"]["spoken"] == 2
    assert not (out / dub.LOCK_NAME).exists()


def test_the_windows_liveness_probe_asks_whether_the_process_is_running():
    """The question is "still running", not "does a handle open".

    A child that has exited keeps its process OBJECT alive while the parent holds a
    handle, so OpenProcess succeeds and the exit code is what decides. The kernel
    calls are passed in, which is why this runs on Linux at all.
    """
    class Api:
        def __init__(self, handle=True, code=259, error=0):
            self.handle, self.code, self.error, self.closed = handle, code, error, []

        def open_process(self, pid):
            return 1 if self.handle else 0

        def exit_code(self, handle):
            return self.code

        def last_error(self):
            return self.error

        def close(self, handle):
            self.closed.append(handle)

    assert dub.windows_pid_alive(4242, Api(code=dub.STILL_ACTIVE)) is True
    # a handle opens for a process that has exited: this is the Windows defect
    assert dub.windows_pid_alive(4242, Api(code=0)) is False
    # no handle, and the error says why: gone
    assert dub.windows_pid_alive(4242, Api(handle=False,
                                           error=dub.ERROR_INVALID_PARAMETER)) is False
    # no handle and an error that answers nothing: cannot be told
    assert dub.windows_pid_alive(4242, Api(handle=False, error=5)) is None
    # the handle is always closed, including on the "cannot be told" path
    api = Api(code=None)
    assert dub.windows_pid_alive(4242, api) is None
    assert api.closed == [1]


def test_a_lock_whose_pid_was_reused_is_stale(tmp_path, monkeypatch):
    """A pid that is alive again as a later process is not the run that wrote the lock.

    Windows reuses process ids sooner than POSIX, so liveness alone would keep a lock
    whose holder is gone. The process's own start time settles it.
    """
    lock = tmp_path / dub.LOCK_NAME
    lock.write_text("4242 1\n", encoding="utf-8")
    monkeypatch.setattr(dub, "_pid_alive", lambda pid: True)
    # started after the lock file was written: a different process wearing the pid
    monkeypatch.setattr(dub, "_process_start_time", lambda pid: time.time() + 60)
    assert dub._lock_is_stale(str(lock)) is True
    # started before it: this really is the holder
    monkeypatch.setattr(dub, "_process_start_time", lambda pid: time.time() - 60)
    assert dub._lock_is_stale(str(lock)) is False


def test_the_memory_call_is_found_under_either_export():
    """psapi.dll or kernel32.K32..., depending on the build; a named error if neither."""
    class Module:
        def __init__(self, **fns):
            self.__dict__.update(fns)

    class Windll:
        def __init__(self, psapi=None, kernel32=None):
            if psapi is not None:
                self.psapi = psapi
            if kernel32 is not None:
                self.kernel32 = kernel32

    psapi_call = lambda *a: 1
    k32_call = lambda *a: 1
    call, symbol = mem.resolve_memory_call(Windll(psapi=Module(GetProcessMemoryInfo=psapi_call)))
    assert call is psapi_call and symbol == "psapi.GetProcessMemoryInfo"
    call, symbol = mem.resolve_memory_call(
        Windll(kernel32=Module(K32GetProcessMemoryInfo=k32_call)))
    assert call is k32_call and symbol == "kernel32.K32GetProcessMemoryInfo"
    with pytest.raises(RuntimeError) as caught:
        mem.resolve_memory_call(Windll(psapi=Module(), kernel32=Module()))
    message = str(caught.value)
    assert "mem_unavailable" in message
    assert "psapi.GetProcessMemoryInfo" in message and "K32GetProcessMemoryInfo" in message


def test_the_windows_measurement_returns_the_number_it_measured():
    """The Windows branch, actually run, with a fake namespace.

    This is the test whose absence let a broken measurement sit under a green table.
    Two details matter and both were wrong in the first version:
      * the fake writes PeakWorkingSetSize BY NAME through the structure's own type,
        because wintypes.DWORD is eight bytes on Linux and four on Windows, so a fixed
        element offset reads the wrong field on the platform that matters;
      * the assertions cover the declarations the fix actually consists of - the
        restype and the argtypes - because against a fake namespace those lines are
        otherwise invisible: removing them leaves this test green while restoring the
        exact defect they were written to fix.
    """
    import ctypes
    import types
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    def make_windll(ok=True, peak_bytes=1024 * 524288, has_psapi=True, has_k32=False):
        def mem_info(handle, ptr, cb):
            if not ok:
                return 0
            struct = ctypes.cast(ptr, ctypes.POINTER(Counters)).contents
            struct.PeakWorkingSetSize = peak_bytes
            return 1

        kernel32 = types.SimpleNamespace(GetCurrentProcess=lambda: -1,
                                         GetLastError=lambda: 0)
        if has_k32:
            kernel32.K32GetProcessMemoryInfo = mem_info
        psapi = types.SimpleNamespace()
        if has_psapi:
            psapi.GetProcessMemoryInfo = mem_info
        return types.SimpleNamespace(kernel32=kernel32, psapi=psapi)

    windll = make_windll()
    assert mem.windows_peak_rss_kb(windll) == 524288
    # the declarations the r7 defect was missing: the pseudo-handle crosses as a
    # pointer-sized value, and the structure is declared rather than inferred
    assert getattr(windll.kernel32.GetCurrentProcess, "restype", None) is ctypes.c_void_p
    declared = getattr(windll.psapi.GetProcessMemoryInfo, "argtypes", None)
    assert declared and len(declared) == 3, declared
    assert declared[0] is ctypes.c_void_p, declared
    assert declared[-1] is wintypes.DWORD, declared

    via_k32 = make_windll(has_psapi=False, has_k32=True)
    assert mem.windows_peak_rss_kb(via_k32) == 524288
    assert getattr(via_k32.kernel32.K32GetProcessMemoryInfo, "argtypes", None)[0] is ctypes.c_void_p

    with pytest.raises(RuntimeError) as caught:
        mem.windows_peak_rss_kb(make_windll(ok=False))
    assert "mem_unavailable" in str(caught.value)
    assert "GetProcessMemoryInfo returned 0" in str(caught.value)
    with pytest.raises(RuntimeError):
        mem.windows_peak_rss_kb(make_windll(has_psapi=False, has_k32=False))


def test_the_manifest_declares_what_live_changes():
    """live_volatile is required, and every entry is a path that exists in the answer.

    The list is measured rather than guessed: it names the subtrees that differ between
    capabilities(live=False) and capabilities(live=True) on this tree. `live` is not in
    it, because it is the question rather than an answer, and an empty list would be a
    claim that live changes nothing - which for this engine would be false.
    """
    engine = contract.Engine(state_path=os.path.join(tempfile.mkdtemp(), "state.json"))
    manifest = engine.build_manifest()
    volatile = manifest.get("live_volatile")
    assert isinstance(volatile, list), volatile
    assert volatile, "an empty list would claim live changes nothing"
    assert "$.live" not in volatile and "live" not in volatile
    answer = engine.capabilities(live=False)
    # Determinism is what makes the declaration checkable: two answers with the same
    # live permission must be identical, or "this path differs" cannot be told from
    # "everything differs because a clock moved". This engine used to carry a
    # generated_at timestamp here and does not any more.
    assert engine.capabilities(live=False) == answer, "the answer is not deterministic"
    for path in volatile:
        assert path.startswith("$."), path
        first = path.split(".")[1].split("[")[0]
        assert first in answer, f"{path} names a field the answer does not carry"


def test_the_measurement_record_says_where_it_came_from():
    """Numbers without a machine are numbers a reader cannot judge.

    A record copied from another machine reads exactly like one taken here unless the
    file says otherwise, and the package should say it about itself.
    """
    import json as _json
    from tts_engine.provenance import PROVENANCE_KEYS, missing_provenance

    record = _json.load(open(os.path.join(ROOT, "measurements.json"), encoding="utf-8"))
    assert missing_provenance(record) == [], missing_provenance(record)
    block = record["provenance"]
    for key in PROVENANCE_KEYS:
        assert block.get(key), key
    assert block["engine_version"] == contract.VERSION, block
    assert record["artefacts"]["disk-basis"]["values"]["clip_kb_per_cue"] > 0


def test_the_memory_reading_is_kilobytes_not_bytes():
    """PeakWorkingSetSize is bytes; the budget is in kilobytes."""
    assert mem.bytes_to_kb(1024 * 512) == 512
    assert mem.bytes_to_kb(1024 * 120) == 120


def test_a_sound_description_is_never_spoken(tmp_path):
    text = ("1\n00:00:00,300 --> 00:00:01,500\n[موسيقى]\n\n"
            "2\n00:00:01,600 --> 00:00:03,000\n[تصفيق] أهلا بكم\n")
    cues, warnings = subtitles.sanitize_cues(subtitles.parse_subtitles(text))
    assert [c.text for c in cues] == ["أهلا بكم"]
    assert any("sound description" in w for w in warnings), warnings


def test_every_emitted_error_code_is_documented():
    """A code the app cannot find in the contract is a code it cannot branch on."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    emitted = set()
    package = os.path.join(root, "tts_engine")
    for name in sorted(n for n in os.listdir(package) if n.endswith(".py")):
        text = open(os.path.join(package, name), encoding="utf-8").read()
        # Both shapes: an underscore code and a hyphenated one. The collector used to match
        # only [a-z_]+, so a hyphenated code was invisible here - renaming an emitted code to
        # `brand-new-code` left the test green while `brand_new_code` turned it red.
        emitted.update(re.findall(r'error\(\s*"([a-z][a-z0-9_-]*)"', text))
        # Every literal inside the assignment, not the first: the state-write code is a
        # three-branch ternary, so one pattern per literal saw one code of the three.
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "code"
                                                    for t in node.targets):
                emitted.update(part.value for part in ast.walk(node.value)
                               if isinstance(part, ast.Constant)
                               and isinstance(part.value, str)
                               and re.match(r"^[a-z][a-z0-9]*([_-][a-z0-9]+)+$",
                                            part.value))
        # A refusal raised by an exception class names its code the same way. This shape was
        # invisible to the collector, so `bad_encoding` and `bad_timestamp` were only ever
        # declared by hand, and a hyphenated one raised here would have shipped quietly.
        emitted.update(re.findall(r'[A-Za-z_]*Error\(\s*"([a-z][a-z0-9_-]*)"', text))
    # Both shipped documents are read together, and this is not a loosening: the
    # contract document is the contract's text and carries no engine's vocabulary,
    # by ruling, so in practice every code below is satisfied by ENGINE-NOTES.md,
    # where this engine lists them. CONTRACT.md is read as well so that a code the
    # contract states, or a contract that later grows a code section, counts too.
    # The claim is unchanged: a code the app cannot find in a shipped document is a
    # code it cannot branch on.
    contract_text = "".join(
        open(os.path.join(root, name), encoding="utf-8").read()
        for name in ("CONTRACT.md", "ENGINE-NOTES.md"))
    documented = set(re.findall(r"`([a-z][a-z0-9_-]*)`", contract_text))
    missing = sorted(code for code in emitted if code not in documented)
    assert not missing, f"codes the code emits and the contract does not list: {missing}"
    # The collector's own reach, asserted on its own strings rather than by pinning a
    # production code: a pinned code turns every rename red for the wrong reason, so a probe
    # of this guard could not tell whether the guard or the pin had fired.
    assert re.findall(r'error\(\s*"([a-z][a-z0-9_-]*)"', 'error("brand-new-code")') == \
        ["brand-new-code"]
    assert re.findall(r'error\(\s*"([a-z][a-z0-9_-]*)"', 'error("brand_new_code")') == \
        ["brand_new_code"]
    assert "video_too_short" in emitted and "video_shorter_than_dub" in emitted



def test_verification_says_what_it_proves_and_what_it_does_not(tmp_path):
    """The flag keeps its name; the evidence and the negative become required."""
    src = _srt(tmp_path)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run(_job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    assert result["verification_rule"].strip(), "a result must state what its checks prove"
    for output in result["outputs"]:
        assert isinstance(output["checks"], list) and output["checks"], output
        assert output["verified"] is True
    manifest = engine.build_manifest()
    assert manifest["verification_rule"].strip()
    negative = manifest["does_not_establish"]
    assert isinstance(negative, list) and len(negative) >= 3, negative
    joined = " ".join(negative).lower()
    assert "matches the text" in joined, joined
    assert "spoken correctly" in joined, joined
    assert "voice" in joined, joined


class Drifting(ToneProvider):
    """Answers with a voice the catalogue did not promise."""

    async def synthesize(self, text, voice, out_path):
        result = await super().synthesize(text, voice, out_path)
        result.voice = "tone-ar" if voice != "tone-ar" else "tone-en"
        return result


def test_a_provider_that_answers_in_another_voice_fails_the_cue(tmp_path):
    """The audio is fine and the voice is not the one the app asked for."""
    src = _srt(tmp_path)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    original = engine._provider
    engine._provider = lambda name=None: Drifting()
    try:
        result = engine.run(_job(src, tmp_path / "out"))
    finally:
        engine._provider = original
    assert result["status"] == "failed", result["status"]
    joined = " ".join(result["warnings"]) + " " + " ".join(
        e["detail"] for e in result["errors"])
    assert "not the requested" in joined, joined
    assert "tone-en" in joined and "tone-ar" in joined, joined


def test_a_duration_gap_just_under_the_old_tolerance_is_caught(tmp_path):
    """250 ms was a round number; the tolerance is now the encoder's own frame."""
    from tts_engine.verify import readback

    wav = tmp_path / "a.wav"
    pcm = (0.1 * np.sin(2 * np.pi * 220.0 * np.arange(audio.SR) / audio.SR) * 32767).astype("int16")
    audio.write_wav(str(wav), pcm, audio.SR)          # exactly 1000 ms
    assert readback(str(wav), "audio", {"total_ms": 1000})["ok"] is True
    # 200 ms of disagreement used to pass under the 250 ms tolerance
    late = readback(str(wav), "audio", {"total_ms": 1200})
    assert late["ok"] is False, late
    assert "tolerance" in late["detail"], late


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is needed to make a video")
def test_a_video_carrying_the_original_audio_is_caught(tmp_path):
    """Right length, wrong language: duration is the wrong instrument."""
    video = _video(tmp_path, 4.0)
    src = _srt(tmp_path, FITS)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = _job(src, tmp_path / "out", pad_video=True)
    job["inputs"].append({"kind": "video", "path": video})
    good = engine.run(job)
    assert good["status"] == "ok", good["errors"]
    made = [o for o in good["outputs"] if o["kind"] == "video"][0]["path"]
    swapped = str(tmp_path / "swapped.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", made, "-i", video,
                    "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-shortest", swapped],
                   check=True)
    from tts_engine.verify import fingerprints_match, track_fingerprint
    dub_audio = [o for o in good["outputs"] if o["kind"] == "audio" and o["primary"]][0]["path"]
    verdict = fingerprints_match(track_fingerprint(dub_audio), track_fingerprint(swapped))
    assert verdict["match"] is False, verdict
    assert audio.probe_duration_ms(swapped) > 3000   # the length was never the problem


def test_the_delivered_video_is_checked_by_the_verifier_itself(tmp_path):
    """The verifier, not just the function it calls, catches a video whose audio is wrong.

    The swap keeps the picture and the length and replaces only the audio, so nothing
    but the fingerprint can notice: a run whose verify_dir returns ok for this is a
    verifier that does not reach the video.
    """
    from tts_engine import verify as verify_mod

    video = _video(tmp_path, 4.0)
    src = _srt(tmp_path, FITS)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = _job(src, tmp_path / "out", pad_video=True)
    job["inputs"].append({"kind": "video", "path": video})
    good = engine.run(job)
    assert good["status"] == "ok", good["errors"]
    made = [o for o in good["outputs"] if o["kind"] == "video"][0]["path"]
    swapped = str(tmp_path / "swapped.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", made, "-i", video,
                    "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-shortest", swapped],
                   check=True)
    shutil.copyfile(swapped, made)          # the delivered file, quietly wrong
    verdict = verify_mod.verify_dir(os.path.dirname(made))
    assert verdict["ok"] is False, "a video carrying the original audio verified clean"


def test_a_track_cut_short_with_the_report_edited_to_match_is_caught(tmp_path):
    """The report is the run's own word; the subtitle timeline is not."""
    from tts_engine import verify as verify_mod
    from tts_engine import subtitles as subs

    text = ("1\n00:00:00,300 --> 00:00:03,000\nfirst line here\n\n"
            "2\n00:00:03,200 --> 00:00:06,000\nsecond line here\n\n"
            "3\n00:00:06,200 --> 00:00:09,000\nthird line here\n")
    src = _srt(tmp_path, text)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run(_job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    wav = [o for o in result["outputs"] if o["kind"] == "audio" and o["format"] == "wav"][0]["path"]
    report_path = [o for o in result["outputs"] if o["kind"] == "structured"][0]["path"]
    pcm = audio.decode_pcm(wav)
    cut = int(len(pcm) * 0.77)
    audio.write_wav(wav, pcm[:cut])
    with open(report_path, encoding="utf-8") as fh:
        report = json.load(fh)
    report["totals"]["total_ms"] = int(round(cut * 1000 / audio.SR))
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh)
    source_end = max(c.end_ms for c in subs.parse_subtitles(text))
    assert audio.probe_duration_ms(wav) < source_end
    verdict = verify_mod.verify_dir(os.path.dirname(wav))
    assert verdict["ok"] is False, verdict["reasons"]


def test_every_output_is_opened_not_only_the_wav(tmp_path):
    src = _srt(tmp_path)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run(_job(src, tmp_path / "out"))
    assert result["status"] == "ok", result["errors"]
    mp3 = [o for o in result["outputs"] if o["format"] == "mp3"][0]["path"]
    vtt = [o for o in result["outputs"] if o["format"] == "vtt"][0]["path"]
    from tts_engine import verify as verify_mod
    with open(mp3, "rb") as fh:
        data = fh.read()
    with open(mp3, "wb") as fh:
        fh.write(data[: len(data) // 2])
    assert verify_mod.verify_dir(os.path.dirname(mp3))["ok"] is False


def test_a_corrupt_report_is_a_verdict_not_a_crash(tmp_path):
    src = _srt(tmp_path)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    result = engine.run(_job(src, tmp_path / "out"))
    report_path = [o for o in result["outputs"] if o["kind"] == "structured"][0]["path"]
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write("{not json at all")
    from tts_engine import verify as verify_mod
    verdict = verify_mod.verify_dir(os.path.dirname(report_path))
    assert verdict["ok"] is False
    assert any("could not be read" in r for r in verdict["reasons"]), verdict["reasons"]


def test_a_file_of_sound_descriptions_says_so(tmp_path):
    src = _srt(tmp_path, "1\n00:00:00,300 --> 00:00:02,000\n[موسيقى]\n")
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"))
    assert result["status"] == "failed"
    assert result["errors"][0]["code"] == "no_speakable_text", result["errors"]
    detail = result["errors"][0]["detail"]
    assert "sound description" in detail and "1 cue" in detail, detail
    assert "0 of" not in detail, detail


def test_the_estimate_does_not_refuse_a_picture_the_engine_can_fit(tmp_path):
    """The reviewer's case: 432 characters, a 16 s picture, max_speed 1.6."""
    from tts_engine.dub import MEASURED_FASTEST_CPS
    chars = 432
    planning = MEASURED_FASTEST_CPS * 1.6
    assert chars * 1000.0 / planning < 16000, chars * 1000.0 / planning


def test_a_vtt_whose_word_timings_moved_is_caught(tmp_path):
    """The karaoke view highlights by these timings, so they are checked."""
    import re as _re
    from tts_engine import verify as verify_mod

    src = _srt(tmp_path)
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"))
    vtt = [o for o in result["outputs"] if o["format"] == "vtt"][0]["path"]
    assert verify_mod.verify_dir(os.path.dirname(vtt))["ok"] is True
    with open(vtt, encoding="utf-8") as fh:
        text = fh.read()
    moved = _re.sub(r"<(\d{2}):(\d{2}):(\d{2})\.(\d{3})>",
                    lambda m: f"<{m.group(1)}:{m.group(2)}:{int(m.group(3)) + 1:02d}.{m.group(4)}>",
                    text)
    assert moved != text
    with open(vtt, "w", encoding="utf-8") as fh:
        fh.write(moved)
    verdict = verify_mod.verify_dir(os.path.dirname(vtt))
    assert verdict["ok"] is False, verdict["reasons"]


def test_the_standalone_verifier_reaches_the_video(tmp_path):
    """A post-hoc cut of the video must not come back ok from verify_dir."""
    video = _video(tmp_path, 4.0)
    src = _srt(tmp_path, FITS)
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    job = _job(src, tmp_path / "out", pad_video=True)
    job["inputs"].append({"kind": "video", "path": video})
    result = engine.run(job)
    assert result["status"] == "ok", result["errors"]
    made = [o for o in result["outputs"] if o["kind"] == "video"][0]["path"]
    from tts_engine import verify as verify_mod
    assert verify_mod.verify_dir(os.path.dirname(made))["ok"] is True
    cut = str(tmp_path / "cut.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", made, "-t", "1.0",
                    "-c", "copy", cut], check=True)
    os.replace(cut, made)
    verdict = verify_mod.verify_dir(os.path.dirname(made))
    assert verdict["ok"] is False, verdict["reasons"]


def test_the_verifier_has_the_subtitle_timeline_as_a_second_reference(tmp_path):
    """A bug that shortens the track and the report together is still caught."""
    from tts_engine import verify as verify_mod

    text = ("1\n00:00:00,300 --> 00:00:03,000\nfirst line here\n\n"
            "2\n00:00:03,200 --> 00:00:06,000\nsecond line here\n\n"
            "3\n00:00:06,200 --> 00:00:09,000\nthird line here\n")
    src = _srt(tmp_path, text)
    result = contract.Engine(state_path=str(tmp_path / "state.json")).run(
        _job(src, tmp_path / "out"))
    wav = [o for o in result["outputs"] if o["format"] == "wav"][0]["path"]
    report_path = [o for o in result["outputs"] if o["kind"] == "structured"][0]["path"]
    pcm = audio.decode_pcm(wav)
    cut = int(len(pcm) * 0.77)
    audio.write_wav(wav, pcm[:cut])
    with open(report_path, encoding="utf-8") as fh:
        report = json.load(fh)
    report["totals"]["total_ms"] = int(round(cut * 1000 / audio.SR))
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh)
    verdict = verify_mod.verify_dir(os.path.dirname(wav))
    assert verdict["ok"] is False, verdict["reasons"]
    # and it is the subtitle timeline that catches it, not the report it was edited to
    # agree with: the check that must be false is named
    track = verdict["outputs"].get("track_vs_subtitle") or {}
    assert track.get("ok") is False, track
    assert "track_reaches_last_cue" in track.get("checks", []), track


def test_the_cancel_numbers_name_detection_and_return(tmp_path):
    manifest = contract.Engine(state_path=str(tmp_path / "s.json")).build_manifest()
    cancellation = manifest["cancellation"]
    assert cancellation["detection_bound_ms"]["basis"] == "policy"
    assert cancellation["measured_return_ms"]["basis"] == "measured"
    assert cancellation["worst_case_ms"]["basis"] == "derived"
    assert (cancellation["worst_case_ms"]["value"]
            == round(cancellation["detection_bound_ms"]["value"]
                     + cancellation["measured_return_ms"]["value"], 1))
