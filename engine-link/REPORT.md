# Sardoon: the engine layer against three real engines

Run at 2026-12-26 08:47:42

## Engines loaded
- **ocr** 1.0.0 (reader), manifest from engine, state at `/tmp/link-state/ocr`
- **tts** 0.4.0 (tts), manifest from file, state at `/tmp/link-state/tts`
- **formats-engine** 1.3.2 (formats), manifest from file, state at `/tmp/link-state/formats-engine`

## Jobs

### image read
- engine: `ocr` (reader)
- reason: it is the only engine that declares read for image input
- rejected tts: cannot do this job: it does not declare read
- rejected formats-engine: cannot do this job: it does not declare read
- cost: 370.5 ms per image, the median of 80 successful runs (range 234 to 1170).
- status: **ok**, 374 ms run
- Finished. 2 file(s): 2 checked by Sardoon itself and 0 read back by the engine only. The engine's outputs do not meet the contract: 2 finding(s). slot structured/en has no primary file, so the app cannot tell which one to show
  - out.json: checked by Sardoon itself
  - out.json: the engine read it back and said, in its own words: re-read 922 bytes and parsed it as ocr/1 (1 pages, 3 lines, sha256 7fcd53fef9e1); the text field carries the sentence 'The engine contract'
  - out.txt: checked by Sardoon itself
  - out.txt: the engine read it back and said, in its own words: re-read 64 bytes, decoded utf-8, and the first line is the sentence this job wrote: 'The engine contract' (sha256 575375a78ed2)
  - `structured` out.json 922 bytes, verified=True :: the engine read back: re-read 922 bytes and parsed it as ocr/1 (1 pages, 3 lines, sha256 7fcd53fef9e1); the text field carries the sentence 'The engine contract'
  - `text` out.txt 64 bytes, verified=True :: the engine read back: re-read 64 bytes, decoded utf-8, and the first line is the sentence this job wrote: 'The engine contract' (sha256 575375a78ed2)

### PDF read
- engine: `ocr` (reader)
- reason: it is the only engine that declares read for pdf input
- rejected tts: cannot do this job: it does not declare read
- rejected formats-engine: cannot do this job: it does not declare read
- cost: 1353 ms per page, the median of 5 successful runs (range 1338.5 to 1412.5).
- status: **ok**, 646 ms run
- Finished. 2 file(s): 2 checked by Sardoon itself and 0 read back by the engine only. The engine's outputs do not meet the contract: 2 finding(s). slot structured/en has no primary file, so the app cannot tell which one to show
  - out.json: checked by Sardoon itself
  - out.json: the engine read it back and said, in its own words: re-read 1416 bytes and parsed it as ocr/1 (2 pages, 5 lines, sha256 6cded2f0223b); the text field carries the sentence 'The engine contract'
  - out.txt: checked by Sardoon itself
  - out.txt: the engine read it back and said, in its own words: re-read 109 bytes, decoded utf-8, and the first line is the sentence this job wrote: 'The engine contract' (sha256 d964d58e8d2a)
  - `structured` out.json 1416 bytes, verified=True :: the engine read back: re-read 1416 bytes and parsed it as ocr/1 (2 pages, 5 lines, sha256 6cded2f0223b); the text field carries the sentence 'The engine contract'
  - `text` out.txt 109 bytes, verified=True :: the engine read back: re-read 109 bytes, decoded utf-8, and the first line is the sentence this job wrote: 'The engine contract' (sha256 d964d58e8d2a)

### video read
- engine: `ocr` (reader)
- reason: it is the only engine that declares read for video input
- chose frame_region = `full` (the engine's declared default)
- chose workers = `2` (two workers read the same frames in the same order and give the same result; 9831.8 ms per 10 s clip, the median of 3 successful runs (range 9644.2 to 9860.3).)
- rejected tts: cannot do this job: it does not declare read
- rejected formats-engine: cannot do this job: it does not declare read
- rejected ocr frame_region `subtitle_band`: cheaper, but reads only the bottom quarter of each frame, so text above it is missed
- rejected ocr workers `1`: the same result at a higher measured cost
- cost: 9831.8 ms per 10 s clip, the median of 3 successful runs (range 9644.2 to 9860.3).
- status: **ok**, 1005 ms run
- Finished. 2 file(s): 2 checked by Sardoon itself and 0 read back by the engine only. The engine's outputs do not meet the contract: 2 finding(s). slot structured/en has no primary file, so the app cannot tell which one to show
  - out.json: checked by Sardoon itself
  - out.json: the engine read it back and said, in its own words: re-read 4419 bytes and parsed it as ocr/1 (8 frames, 1 cues, 16 lines, sha256 ec0d7e1769f8); the text field carries the sentence 'TEXT AT THE TOP'
  - out.txt: checked by Sardoon itself
  - out.txt: the engine read it back and said, in its own words: re-read 35 bytes, decoded utf-8, and the first line is the sentence this job wrote: 'TEXT AT THE TOP' (sha256 7763ccc3336b)
  - `structured` out.json 4419 bytes, verified=True :: the engine read back: re-read 4419 bytes and parsed it as ocr/1 (8 frames, 1 cues, 16 lines, sha256 ec0d7e1769f8); the text field carries the sentence 'TEXT AT THE TOP'
  - `text` out.txt 35 bytes, verified=True :: the engine read back: re-read 35 bytes, decoded utf-8, and the first line is the sentence this job wrote: 'TEXT AT THE TOP' (sha256 7763ccc3336b)

### dub
- engine: `tts` (tts)
- reason: it is the only engine that declares dub for subtitles input
- chose voice[en] = `` (the engine picks the voice for en itself, preferring its main region's voice; every voice it lists is offered in the choices)
- rejected ocr: cannot do this job: it does not declare dub
- rejected formats-engine: cannot do this job: it does not declare dub
- cost: 131.5 ms per audio second, the median of 3 successful runs (range 117.9 to 172.8).
- status: **ok**, 1374 ms run
- Finished. 6 file(s): 4 checked by Sardoon itself and 2 read back by the engine only. The engine's outputs do not meet the contract: 5 finding(s). report_en.json is a file output of kind 'report'; a file output's kind is one of text, structured, audio, video, subtitles, image
  - dub_en.wav: the engine read it back; Sardoon did not check what is inside
  - dub_en.mp3: the engine read it back; Sardoon did not check what is inside
  - dub_en.srt: checked by Sardoon itself
  - dub_en.srt: the engine read it back and said, in its own words: parsed 2 cues
  - dub_en.words.vtt: checked by Sardoon itself
  - dub_en.words.vtt: the engine read it back and said, in its own words: parsed 2 cues
  - report_en.json: checked by Sardoon itself
  - report_en.json: the engine read it back and said, in its own words: parsed report with 2 cues
  - report_en.md: checked by Sardoon itself
  - report_en.md: the engine read it back and said, in its own words: read 515 characters of report
  - `audio` dub_en.wav 228046 bytes, verified=False :: the engine read back: decoded 4750 ms of audio
  - `audio` dub_en.mp3 96525 bytes, verified=False :: the engine read back: decoded 4750 ms of audio
  - `subtitles` dub_en.srt 132 bytes, verified=True :: the engine read back: parsed 2 cues
  - `subtitles` dub_en.words.vtt 302 bytes, verified=True :: the engine read back: parsed 2 cues
  - `report` report_en.json 3182 bytes, verified=True :: the engine read back: parsed report with 2 cues
  - `report` report_en.md 515 bytes, verified=True :: the engine read back: read 515 characters of report
  - result document: path /tmp/link-out/dub/job-064740-5-d9443d-6e279d88/en/report_en.json

### media conversion
- engine: `formats-engine` (formats)
- reason: it is the only engine that declares convert for media input
- chose target_format = `mkv` (you asked for this)
- rejected ocr: cannot do this job: it does not declare convert
- rejected tts: cannot do this job: it does not declare convert
- cost: cost unknown: 1 of the 3 successful runs it needs
- status: **ok**, 171 ms run
- Finished. 1 file(s): 0 checked by Sardoon itself and 1 read back by the engine only. The engine's outputs do not meet the contract: 2 finding(s). clip.mkv is a file output of kind 'media'; a file output's kind is one of text, structured, audio, video, subtitles, image
  - clip.mkv: the engine read it back; Sardoon did not check what is inside
  - `media` clip.mkv 20777 bytes, verified=False :: the engine read back: read back as ('matroska', 'webm') (ready): audio can be decoded
  - result document: document in the result

## Nothing written outside the two directories
- engine packages unchanged: yes
- files created outside ['/tmp/link-state', '/tmp/link-out'] while the jobs ran: 0
- engine-declared state files outside the state root: none
