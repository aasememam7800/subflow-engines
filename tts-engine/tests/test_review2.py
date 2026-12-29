"""One test per finding of the second independent review (N1-N11)."""
import asyncio
import os
import subprocess
import sys

import pytest

from tts_engine import Target, subtitles
from tts_engine.dub import DubOptions, dub_file, dub_targets
from tts_engine.providers.tone import ToneProvider
from tts_engine.verify import verify_dir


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


def test_language_labels_keep_the_region():
    assert Target("ar-EG").label() == "ar-eg"
    assert Target("ar-SA").label() == "ar-sa"
    assert Target("ar-EG").label() != Target("ar-SA").label()


def test_two_targets_for_one_directory_are_refused(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text(SRT3, encoding="utf-8")
    opts = DubOptions(voice="", out_dir=str(tmp_path / "out"), provider="tone")
    with pytest.raises(ValueError) as err:
        asyncio.run(dub_targets(str(src), [Target("ar", "tone-ar"), Target("ar", "tone-ar")],
                                opts, ToneProvider()))
    assert "same directory" in str(err.value)


def test_two_regions_of_one_language_do_not_collide(tmp_path):
    class TwoArabic(ToneProvider):
        async def list_voices(self):
            from tts_engine.models import Voice
            return [Voice("eg", "ar-EG"), Voice("sa", "ar-SA")]

    src = tmp_path / "in.srt"
    src.write_text(SRT3, encoding="utf-8")
    opts = DubOptions(voice="", out_dir=str(tmp_path / "out"), provider="tone")
    reports = asyncio.run(dub_targets(str(src), [Target("ar-EG", "eg"), Target("ar-SA", "sa")],
                                      opts, TwoArabic()))
    assert set(reports) == {"ar-eg", "ar-sa"}
    assert reports["ar-eg"]["out_dir"] != reports["ar-sa"]["out_dir"]


def test_damaged_utf8_arabic_is_not_spoken_as_mojibake(tmp_path):
    text = "1\n00:00:00,500 --> 00:00:02,000\nأهلاً بيكم في البيت\n"
    path = tmp_path / "ar.srt"
    path.write_bytes(text.encode("utf-8") + b"\xff")
    raw, encoding, warning = subtitles.read_subtitle_file(str(path))
    assert "أهلاً بيكم" in raw
    assert "ط£" not in raw and "ظ‡" not in raw
    assert encoding == "utf-8/replace"
    assert "damaged" in warning


def test_utf16_subtitle_is_read(tmp_path):
    text = "1\n00:00:00,500 --> 00:00:02,000\nأهلاً بيكم\n"
    path = tmp_path / "ar16.srt"
    path.write_bytes(text.encode("utf-16"))
    raw, encoding, warning = subtitles.read_subtitle_file(str(path))
    assert encoding == "utf-16"
    cues = subtitles.parse_subtitles(raw)
    assert cues and cues[0].text == "أهلاً بيكم"


class _FailsOnCue(ToneProvider):
    def __init__(self, bad=2):
        super().__init__()
        self.bad = bad

    async def synthesize(self, text, voice, out_path):
        if f"cue_{self.bad:04d}" in out_path:
            raise RuntimeError("simulated failure")
        return await super().synthesize(text, voice, out_path)


def test_words_vtt_keeps_a_failed_cue(tmp_path):
    report = run_dub(tmp_path, SRT3, provider=_FailsOnCue(2))
    vtt = open(os.path.join(report["out_dir"], report["files"]["words_vtt"]), encoding="utf-8").read()
    assert "second line" in vtt


def test_verify_memory_is_flat_on_a_ten_minute_track(tmp_path, request):
    def fmt(ms):
        h, r = divmod(ms, 3600000); m, r = divmod(r, 60000); s, x = divmod(r, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{x:03d}"

    src = tmp_path / "in.srt"
    src.write_text("\n".join(
        f"{i+1}\n{fmt(i*6000)} --> {fmt(i*6000+5900)}\nline {i}\n" for i in range(100)),
        encoding="utf-8")
    opts = DubOptions(voice="tone-ar", out_dir=str(tmp_path / "out"), provider="tone",
                      fmt="wav", keep_clips=False, max_parallel=1, allow_script_mismatch=True)
    asyncio.run(dub_file(str(src), opts, ToneProvider()))

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import sys; sys.path.insert(0, sys.argv[1]);"
            "from tts_engine.mem import peak_rss_kb;"
            "from tts_engine.verify import verify_dir;"
            "r = verify_dir(sys.argv[2]);"
            "\ntry:\n    print(peak_rss_kb(), r['ok'])"
            "\nexcept RuntimeError as exc:\n    print(f\"mem_unavailable: {exc}\")")
    proc = subprocess.run([sys.executable, "-c", code, root, opts.out_dir],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    first = proc.stdout.split()[0]
    if first.startswith("mem_unavailable"):
        # a named limit, not a number: this machine cannot measure peak memory
        pytest.skip(proc.stdout.strip())
    peak_kb = int(first)
    request.config._memory_budget_lines.append(
        f"{request.node.name}: peak {peak_kb} kB against a 150000 kB budget")
    assert peak_kb > 5_000, f"verify peak RSS {peak_kb} kB is not a plausible measurement"
    assert peak_kb < 150_000, f"verify peak RSS {peak_kb} kB"


def test_our_own_karaoke_vtt_is_not_read_out_loud(tmp_path):
    report = run_dub(tmp_path, SRT3)
    vtt = open(os.path.join(report["out_dir"], report["files"]["words_vtt"]), encoding="utf-8").read()
    cues = subtitles.parse_subtitles(vtt)
    assert cues
    for cue in cues:
        assert "<00:" not in subtitles.strip_markup(cue.text)


def test_markup_only_cue_is_reported_not_silently_dropped(tmp_path):
    srt = "1\n00:00:00,300 --> 00:00:02,000\n<i></i>\n\n2\n00:00:02,300 --> 00:00:04,000\nreal line\n"
    report = run_dub(tmp_path, srt)
    assert any("only styling" in w for w in report["warnings"])
    assert report["totals"]["spoken"] == 1


def test_overlapping_input_cues_are_moved_and_reported(tmp_path):
    srt = ("1\n00:00:00,300 --> 00:00:03,000\nfirst line here\n\n"
           "2\n00:00:01,000 --> 00:00:04,000\nsecond line here\n")
    report = run_dub(tmp_path, srt)
    assert any("inside cue" in w for w in report["warnings"])
    assert report["totals"]["cues"] == 2


def test_no_full_length_scratch_file_is_written(tmp_path):
    # clips are dropped by default now; this test inspects them, so it asks
    report = run_dub(tmp_path, SRT3, keep_clips=True)
    clips = os.path.join(report["out_dir"], "clips")
    names = os.listdir(clips)
    assert "mix.tmp" not in names
    biggest = max(os.path.getsize(os.path.join(clips, n)) for n in names)
    assert biggest < os.path.getsize(os.path.join(report["out_dir"], report["files"]["wav"]))


# design point: the engine speaks text, it does not translate -----------------
def test_arabic_text_with_an_english_voice_is_refused_plainly(tmp_path):
    from tts_engine.targets import VoiceLanguageError
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nأهلاً بيكم في البيت\n", encoding="utf-8")
    opts = DubOptions(voice="tone-en", out_dir=str(tmp_path / "out"), provider="tone")
    with pytest.raises(VoiceLanguageError) as err:
        asyncio.run(dub_file(str(src), opts, ToneProvider()))
    message = str(err.value)
    assert "arabic script" in message and "latin" in message
    assert "does not translate" in message


def test_script_mismatch_can_be_allowed_explicitly(tmp_path):
    src = tmp_path / "in.srt"
    src.write_text("1\n00:00:00,500 --> 00:00:02,000\nأهلاً بيكم في البيت\n", encoding="utf-8")
    opts = DubOptions(voice="tone-en", out_dir=str(tmp_path / "out"), provider="tone",
                      allow_script_mismatch=True)
    report = asyncio.run(dub_file(str(src), opts, ToneProvider()))
    assert report["totals"]["spoken"] == 1
