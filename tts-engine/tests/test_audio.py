import asyncio
import os

import numpy as np

from tts_engine import audio
from tts_engine.providers.tone import ToneProvider


def test_tone_provider_is_deterministic(tmp_path):
    provider = ToneProvider()
    a = asyncio.run(provider.synthesize("hello world", "tone-en", str(tmp_path / "a.wav")))
    b = asyncio.run(provider.synthesize("hello world", "tone-en", str(tmp_path / "b.wav")))
    assert a.duration_ms == b.duration_ms == provider.duration_ms("hello world")
    c = asyncio.run(provider.synthesize("hello world again", "tone-en", str(tmp_path / "c.wav")))
    assert c.duration_ms > a.duration_ms


def test_tone_word_boundaries_cover_the_clip(tmp_path):
    provider = ToneProvider()
    result = asyncio.run(provider.synthesize("one two three", "tone-en", str(tmp_path / "w.wav")))
    assert [w.text for w in result.words] == ["one", "two", "three"]
    assert result.words[0].start_ms >= provider.lead_ms - 5
    starts = [w.start_ms for w in result.words]
    assert starts == sorted(starts)
    assert result.words[-1].start_ms < result.duration_ms


def test_render_clip_compresses_without_changing_pitch_or_length_maths(tmp_path):
    provider = ToneProvider()
    path = str(tmp_path / "clip.wav")
    result = asyncio.run(provider.synthesize("a" * 60, "tone-en", path))
    natural = audio.render_clip(path, 1.0)
    fast = audio.render_clip(path, 1.5)
    assert abs(len(fast) - len(natural) / 1.5) < audio.SR * 0.05
    spec = np.abs(np.fft.rfft(natural.astype(np.float64)))
    peak_hz = np.argmax(spec) * audio.SR / len(natural)
    assert 200 <= peak_hz <= 240


def test_level_matching_evens_out_two_clips(tmp_path):
    from tts_engine.dub import DubOptions, _level_match
    provider = ToneProvider()
    quiet = asyncio.run(provider.synthesize("x" * 20, "tone-en", str(tmp_path / "q.wav")))
    pcm = audio.decode_pcm(quiet.audio_path)
    opts = DubOptions(voice="tone-en", out_dir=str(tmp_path))
    louder = audio.apply_gain(pcm, 6.0)
    a = _level_match(pcm, opts)
    b = _level_match(louder, opts)
    assert abs(audio.rms_dbfs(a) - audio.rms_dbfs(b)) < 1.5
    assert audio.peak_dbfs(a) <= -0.9


def test_write_and_read_wav_round_trip(tmp_path):
    pcm = (np.sin(np.linspace(0, 100, 2400)) * 5000).astype(np.int16)
    path = str(tmp_path / "t.wav")
    audio.write_wav(path, pcm)
    assert audio.probe_duration_ms(path) == 100
    back = audio.decode_pcm(path)
    assert len(back) == 2400


def test_mux_replaces_or_keeps_the_original_track(tmp_path):
    import subprocess
    from tts_engine.mux import mux_dub
    ff = audio.ffmpeg_bin()
    video = str(tmp_path / "v.mp4")
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=24000",
                    "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", video], check=True)
    dub = str(tmp_path / "dub.wav")
    pcm = (np.sin(np.linspace(0, 4000, 48000)) * 8000).astype(np.int16)
    audio.write_wav(dub, pcm)
    out_replace = mux_dub(video, dub, str(tmp_path / "r.mp4"), mode="replace")
    out_mix = mux_dub(video, dub, str(tmp_path / "m.mp4"), mode="mix", original_gain_db=-12)
    assert audio.probe_duration_ms(out_replace) > 1000
    assert audio.probe_duration_ms(out_mix) > 1000
    assert os.path.getsize(out_replace) > 1000


def test_mux_mix_falls_back_when_the_video_has_no_audio(tmp_path):
    import subprocess
    from tts_engine.mux import mux_dub
    ff = audio.ffmpeg_bin()
    video = str(tmp_path / "silent.mp4")
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10",
                    "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-an", video], check=True)
    dub = str(tmp_path / "dub.wav")
    audio.write_wav(dub, (np.sin(np.linspace(0, 4000, 48000)) * 8000).astype(np.int16))
    out = mux_dub(video, dub, str(tmp_path / "o.mp4"), mode="mix")
    assert audio.has_audio_stream(out)
    assert audio.probe_duration_ms(out) >= 1900


def test_mux_removes_a_failed_output(tmp_path):
    import pytest
    from tts_engine.mux import mux_dub
    bad = str(tmp_path / "bad.mp4")
    open(bad, "wb").write(b"not a video")
    dub = str(tmp_path / "dub.wav")
    audio.write_wav(dub, np.zeros(2400, dtype=np.int16))
    with pytest.raises(RuntimeError):
        mux_dub(bad, dub, str(tmp_path / "out.mp4"))
    assert not (tmp_path / "out.mp4").exists()
