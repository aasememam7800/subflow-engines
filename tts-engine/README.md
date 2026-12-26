# tts_engine - voices and subtitle synchronisation

A standalone piece: it turns a subtitle file into a spoken track whose speech
lands on the subtitle timings, and writes back subtitles that match the audio it
produced. It is not wired into SubFlow and nothing here is imported by the app
build.

## What it does

1. **Voices.** Lists the voices a provider offers (language, gender, name) and
   synthesizes text with the chosen one. The Edge provider carries 309 neural
   voices, 32 of them Arabic (ar-EG-SalmaNeural, ar-EG-ShakirNeural, ...).
2. **Synchronisation.** Each cue gets a slot that ends where the next cue starts.
   Speech that fits plays from the cue start. Speech that is too long is
   time-compressed with `atempo` (pitch kept) up to `max_speed`, and anything
   that still does not fit is reported as overflow instead of silently sliding
   across the video. An optional `shift` policy pushes later cues instead.
3. **Silence trimming.** Provider audio arrives padded with leading silence
   (measured 120-200 ms on Edge). The engine trims every clip to its audible
   speech before placing it, which is the difference between a dub that starts
   on the cue and one that is consistently late.
4. **Level matching.** Each cue is brought to the same RMS (-20 dBFS target,
   capped boost, peak guard) so short and long sentences do not jump in volume.
5. **Outputs.** `dub.wav`, `dub.mp3`, retimed `dub.srt`, word-level
   `dub.words.vtt` (inline karaoke timestamps), `report.json`, `report.md`, and
   optionally a video with the dub muxed in (`replace` or `mix` with the
   original at -12 dB).
6. **Verification.** `verify` re-reads the rendered track, finds where speech
   actually starts, and compares it with the plan. It fails on drift, on a
   retimed subtitle that overlaps, on clipping, and on a cue it cannot find.

## Quick start

```bash
pip install -r requirements.txt          # edge-tts + numpy
# ffmpeg and ffprobe must be on PATH (TTS_FFMPEG / TTS_FFPROBE override)

python3 -m tts_engine voices --lang ar
python3 -m tts_engine dub --srt samples/ar_demo.srt \
        --voice ar-EG-SalmaNeural --out out/demo --verify
python3 -m tts_engine verify --dir out/demo
```

Video:

```bash
python3 -m tts_engine dub --srt samples/en_demo.srt --voice en-US-AriaNeural \
        --out out/en --video input.mp4 --video-out out/en/dubbed.mp4 --mux-mode mix
```

## Options that matter

| flag | default | meaning |
| --- | --- | --- |
| `--max-speed` | 1.6 | hardest time-compression allowed |
| `--min-gap` | 40 ms | silence kept between two cues' speech |
| `--start-mode` | `cue_start` | or `center` inside the slot |
| `--overflow-policy` | `report` | or `shift` (push later cues, capped at 1.5 s) |
| `--total-ms` | subtitle end + 250 ms | fixed track length (use the video length) |
| `--max-parallel` | 4 | concurrent synthesis requests |
| `--keep-markup` | off | speak subtitle styling out loud |

## Python API

```python
import asyncio
from tts_engine.dub import DubOptions, dub_file
from tts_engine.providers import get_provider

opts = DubOptions(voice="ar-EG-SalmaNeural", out_dir="out/demo")
report = asyncio.run(dub_file("in.srt", opts, get_provider("edge")))
print(report["totals"])
```

## Layout

```
tts_engine/models.py        Voice, Cue, WordTiming, SynthResult
tts_engine/subtitles.py     SRT/VTT parse, write, wrap, markup stripping
tts_engine/audio.py         ffmpeg/ffprobe, PCM, tempo, trim, level, envelope
tts_engine/sync.py          slot fitting: rate, overflow, placement, retiming
tts_engine/dub.py           orchestration and reports
tts_engine/verify.py        independent measurement of the rendered track
tts_engine/mux.py           dub onto the picture
tts_engine/providers/       base contract, edge (network), tone (test double)
```

Providers synthesize at natural pace; the synchroniser owns timing. That split
is what lets a licensed voice provider be added later without touching the
timing code.

## Not implemented

- ASS/SSA input and styling; SRT and WebVTT only.
- Offline voices. Edge needs internet. `tone` is a test double, not speech.
- Several voices per file (per character or per language).
- Phoneme-level lip sync; alignment is per cue.
- Loudness compliance (EBU R128) and ducking curves; only per-cue RMS and a
  fixed original-track gain in `mix`.
- Automatic text shortening when a cue cannot fit at `max_speed`.

## Notes for the commercial build

Edge voices come from Microsoft's service through the `edge-tts` client. That is
fine for testing, but shipping it commercially means checking Microsoft's terms
and limits, or pointing the provider interface at a licensed API (Azure Speech,
ElevenLabs) or local models (Piper). The engine has no code that assumes Edge:
`TTSProvider` needs `list_voices` and `synthesize`.
