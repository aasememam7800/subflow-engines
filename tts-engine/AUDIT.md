# Audit - 26 December 2026

Everything below was run on this machine, in this order, against the code in this
folder. Nothing here touched the SubFlow tree.

Environment: Python 3.10.12, numpy 2.2.6, edge-tts 7.4.2, ffmpeg 8.1.3.
Voices came from the live Microsoft Edge endpoint over the network.

## 1. Test suite

| run | command | result |
| --- | --- | --- |
| offline | `python3 -m pytest -q tests/` | **36 passed, 3 skipped** (1.3 s) |
| live | `RUN_LIVE_TTS=1 python3 -m pytest -q tests/test_edge_live.py` | **3 passed** (2.2 s) |

The 3 skipped tests are the live ones; they are skipped by default so the suite
runs with no network.

What the offline tests actually pin down, rather than just execute:

- slot maths: exact fit, 1.47x compression, compression stopping at `max_speed`
  with overflow 90 ms on a hand-computed case, min-gap, centring, a cue with no
  room at all, the last cue bounded by the track length, the `shift` policy
  moving the next cue to 2040 ms;
- word timings scaled by exactly 1/rate (500 ms word -> 340 ms at 1.47x);
- retimed subtitles never overlap even when the audio overflows;
- SRT/VTT parsing: BOM, CRLF, missing blank line between cues, `mm:ss.mmm`,
  cue settings after the arrow, numeric cue text kept, broken timestamps
  dropped;
- end-to-end with a deterministic provider: files produced, rendered length
  equals the declared length to 0 ms, measured onsets within 20 ms of plan,
  markup not spoken but kept in the subtitle, a failed cue recorded without
  losing the other cues, parallel synthesis identical to serial.

## 2. Live runs, measured

`verify` re-reads the rendered WAV, finds rising edges of sound, and compares
them with the plan. Offsets are measured audio against planned position.

| run | voice | cues | track | compression | onset mean / max | length error max | verify |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `out/live_ar` (samples/ar_demo.srt) | ar-EG-SalmaNeural | 4 | 12.65 s | 2 cues, max 1.362x | 20 ms / 30 ms | 70 ms | **pass** |
| `out/live_en` (samples/en_demo.srt) | en-US-AriaNeural | 3 | 9.15 s | none | 33 ms / 40 ms | 200 ms | **pass** |
| `out/stress_ar` (20 cues) | ar-EG-SalmaNeural | 20 | 119.73 s | none | 26 ms / 44 ms | 120 ms | **pass** |
| `out/tight_ar` (deliberately too tight) | ar-EG-ShakirNeural | 3 | 6.09 s | 2 overflow, 1 overlap | 25 ms / 40 ms | n/a | **fail, by design** |

Rendered length equalled the declared length exactly (0 ms error) in all four
runs. No clipping in any run (clip fraction 0.000000).

Speed: 20 cues / 120 s of audio in 8.0 s wall clock at 4 parallel requests
(~15x real time, dominated by the network); the 4-cue demo took 2.3 s.

## 3. A real defect the verifier caught

The first live run **failed**: onsets were 150, 120, 160 and 200 ms late, mean
157.5 ms. Cause: Edge audio starts with 100-200 ms of silence, and placing the
file at the cue start puts the silence on the cue and the speech after it. Every
cue was late by the same amount - the classic dub drift that sounds "almost
right".

Fix: trim each clip to its audible speech (10 ms frames, -40 dB below peak,
25 ms guard band) before planning, and shift word boundaries by the trimmed
amount. Same four cues after the fix: 30, 10, 10, 30 ms, mean 20 ms.

That is the reason `verify` exists as a separate pass: the planner cannot see
this, because from its point of view every clip started exactly on time.

A second defect came out of the first real mux attempt: `mix` mode asked ffmpeg
to blend the original track, which fails outright when the video has no audio
stream, and left a half-written mp4 behind. Fixed by probing the input and
falling back to `replace`, and by deleting a partial output on any mux failure.
Two tests cover it.

## 4. Deliberate failure, to show it is not a rubber stamp

`out/tight_ar` gives three cues slots shorter than their speech on purpose.
Result: 2 overflow, 1 overlap, warning "cue 1 speech runs 1838 ms into cue 2",
and `verify` returns `ok: false` with "1 cue(s) not found in the track" - the
second cue's onset cannot be found because the first cue's audio is still
running over it. The engine reports the problem and refuses to call the run
good; it does not silently produce a broken file that looks fine.

## 5. What was verified

- Speech lands on the cue: 20-44 ms measured onset error on real voices, over
  27 live cues and 120 s of audio.
- Speech stops where it should: rendered cue lengths within 70-200 ms of the
  declared speech length (the slack is trailing room tone and natural pauses).
- Compression really happens and really fits: a cue needing 2.52x is rendered
  at 2.52x and stops 3960 ms into a 3960 ms slot (offline test, exact).
- Volume is even across cues: two clips 6 dB apart come out within 1.5 dB.
- Outputs are consistent: retimed SRT parses back clean, never overlaps, one
  cue per spoken line; word VTT is monotonic inside each cue.
- The video mux carries the dub: 12.64 s mp4, H.264 + AAC, audio RMS -21.1 dBFS,
  peak -5.1 dBFS, Arabic subtitles render shaped and right-to-left when burned
  (checked by eye on two extracted frames).
- 309 voices listed, 32 Arabic; `ar-EG-SalmaNeural` and `ar-EG-ShakirNeural`
  both synthesize with word boundaries.

## 6. What was not verified

- **Pronunciation quality.** Nobody listened to the output and no speech
  recogniser was run over it. Duration, word boundaries and timing are measured;
  "does Salma say the words correctly" is not.
- **Windows.** Everything ran on Linux with this ffmpeg build. The code is pure
  Python plus ffmpeg and has no platform-specific call, but it has not run on
  Windows, and the audio has not been played through a Windows player.
- **Long files.** The largest real run was 2 minutes. A 2-hour film would hold
  ~2000 clips on disk and a ~700 MB int16 buffer at 24 kHz mono (about 170 MB
  if it were float32 at 16 kHz); memory behaviour at that size is untested.
- **ASS/SSA input.** Not supported, so a SubFlow project using ASS would need
  conversion first.
- **Offline voices.** Edge requires internet. No local voice was tested.
- **Several voices per file.** One voice per run.
- **Lip sync.** Cue-level only; nothing aligns to mouth movements.
- **Edge terms.** Whether this voice source may be used in a commercial product
  is a licensing question, not a technical one, and it was not checked.

## 7. Known limits of the engine itself

- When speech does not fit even at `max_speed`, the default is to report it and
  let the audio overlap the next cue. `--overflow-policy shift` moves later cues
  (capped at 1.5 s) instead. Neither shortens the text; that decision needs a
  product rule.
- Level matching is per-cue RMS, not EBU R128, and `mix` mode applies one fixed
  gain to the original track instead of ducking under speech.
- `--start-mode center` shifts speech later inside its slot; it never starts
  before the cue.
- The `tone` provider is a test double that writes a 220 Hz tone. It exists so
  the timing tests can be exact and offline; it is not a voice.
