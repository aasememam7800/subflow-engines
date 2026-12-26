# Sardoon: the engine layer against three real engines

> **This run predates 1.3.11.** It is the transcript of the run at the top of the
> file and is left as it was recorded. Two things changed after it: the name
> re-check in `_read_descriptor` reports "no file index" separately from "the
> file was replaced" (`Output.name_check`), and a package that cannot load is
> accounted for by `EngineLink.discovery_account()`. Neither changes a result
> below.

Run at 2026-12-26 09:26:04

## Engines loaded
- **ocr** 1.0.0 (reader), manifest from file, state at `/tmp/ls6/ocr`
- **tts** 0.4.0 (tts), manifest from file, state at `/tmp/ls6/tts`
- **formats-engine** 1.3.2 (formats), manifest from file, state at `/tmp/ls6/formats-engine`

## Jobs

### image read
- engine: `ocr` (reader)
- reason: it is the only engine that declares read for image input
- rejected tts: cannot do this job: it does not declare read
- rejected formats-engine: cannot do this job: it does not declare read
- cost: 370.5 ms per image, the median of 80 successful runs (range 234 to 1170).
- status: **ok**, 379 ms run, waited 0 ms for the lock
- Finished. 2 file(s): 2 checked by Sardoon itself and 0 read back by the engine only.
  - job-072600-1-316243.json: checked by Sardoon itself
  - job-072600-1-316243.json: the engine read it back and said, in its own words: re-read 1066 bytes and parsed them as ocr/1 (1 pages, 3 lines); sha256 b353b9153380ce835a4d30adc17764d8558d8d3eeeb65255812777ab5aa4e269; the text field carries the sentence 'The engine contract'
  - job-072600-1-316243.txt: checked by Sardoon itself
  - job-072600-1-316243.txt: the engine read it back and said, in its own words: re-read 64 bytes and decoded them as utf-8; sha256 575375a78ed28a0ac02d7a3ab202d4784759e04c6d284fd1b1242263e9bba057; the first line is the sentence this job wrote: 'The engine contract'
  - `structured` job-072600-1-316243.json 1066 bytes, verified=True :: the engine read back: re-read 1066 bytes and parsed them as ocr/1 (1 pages, 3 lines); sha256 b353b9153380ce835a4d30adc17764d8558d8d3eeeb65255812777ab5aa4e269; the text field carries the sentence 'The engine contract'
  - `text` job-072600-1-316243.txt 64 bytes, verified=True :: the engine read back: re-read 64 bytes and decoded them as utf-8; sha256 575375a78ed28a0ac02d7a3ab202d4784759e04c6d284fd1b1242263e9bba057; the first line is the sentence this job wrote: 'The engine contract'

### PDF read
- engine: `ocr` (reader)
- reason: it is the only engine that declares read for pdf input
- rejected tts: cannot do this job: it does not declare read
- rejected formats-engine: cannot do this job: it does not declare read
- cost: 1353 ms per page, the median of 5 successful runs (range 1338.5 to 1412.5).
- status: **ok**, 651 ms run
- Finished. 2 file(s): 2 checked by Sardoon itself and 0 read back by the engine only.
  - job-072601-2-a387c4.json: checked by Sardoon itself
  - job-072601-2-a387c4.json: the engine read it back and said, in its own words: re-read 1705 bytes and parsed them as ocr/1 (2 pages, 5 lines); sha256 a74b4fb63dfd82802cf96f310aa0349a258b3ce7a276354cc83367352d57d244; the text field carries the sentence 'The engine contract'
  - job-072601-2-a387c4.txt: checked by Sardoon itself
  - job-072601-2-a387c4.txt: the engine read it back and said, in its own words: re-read 109 bytes and decoded them as utf-8; sha256 d964d58e8d2a1218ceb517ca760ac5b9fc944c090d70df3d8fe91bb39a1b6637; the first line is the sentence this job wrote: 'The engine contract'
  - `structured` job-072601-2-a387c4.json 1705 bytes, verified=True :: the engine read back: re-read 1705 bytes and parsed them as ocr/1 (2 pages, 5 lines); sha256 a74b4fb63dfd82802cf96f310aa0349a258b3ce7a276354cc83367352d57d244; the text field carries the sentence 'The engine contract'
  - `text` job-072601-2-a387c4.txt 109 bytes, verified=True :: the engine read back: re-read 109 bytes and decoded them as utf-8; sha256 d964d58e8d2a1218ceb517ca760ac5b9fc944c090d70df3d8fe91bb39a1b6637; the first line is the sentence this job wrote: 'The engine contract'

### video read
- engine: `ocr` (reader)
- reason: it is the only engine that declares read for video input
- chose frame_region = `subtitle_band` (the engine's declared default)
- chose workers = `2` (two workers read the same frames in the same order and give the same result; 6598.6 ms per 10 s clip, the median of 3 successful runs (range 6554.6 to 6735.9).)
- rejected tts: cannot do this job: it does not declare read
- rejected formats-engine: cannot do this job: it does not declare read
- rejected ocr frame_region `full`: offered, and not cheaper than the default on this machine
- rejected ocr workers `1`: the same result at a higher measured cost
- cost: 6598.6 ms per 10 s clip, the median of 3 successful runs (range 6554.6 to 6735.9).
- status: **ok**, 690 ms run
- Finished. 2 file(s): 2 checked by Sardoon itself and 0 read back by the engine only.
  - job-072601-4-83614f.json: checked by Sardoon itself
  - job-072601-4-83614f.json: the engine read it back and said, in its own words: re-read 2938 bytes and parsed them as ocr/1 (8 frames, 1 cues, 8 lines); sha256 947864518d1da32aa4a280f5d3201184fe012a64a3974646ea7698a47fc668f9; the text field carries the sentence 'BURNED IN SUBTITLE'
  - job-072601-4-83614f.txt: checked by Sardoon itself
  - job-072601-4-83614f.txt: the engine read it back and said, in its own words: re-read 19 bytes and decoded them as utf-8; sha256 2ad98e0e7f4afd81ae6886a8836c2530692062cf1b3ffc2c1b9a2c3552806a4a; the first line is the sentence this job wrote: 'BURNED IN SUBTITLE'
  - `structured` job-072601-4-83614f.json 2938 bytes, verified=True :: the engine read back: re-read 2938 bytes and parsed them as ocr/1 (8 frames, 1 cues, 8 lines); sha256 947864518d1da32aa4a280f5d3201184fe012a64a3974646ea7698a47fc668f9; the text field carries the sentence 'BURNED IN SUBTITLE'
  - `text` job-072601-4-83614f.txt 19 bytes, verified=True :: the engine read back: re-read 19 bytes and decoded them as utf-8; sha256 2ad98e0e7f4afd81ae6886a8836c2530692062cf1b3ffc2c1b9a2c3552806a4a; the first line is the sentence this job wrote: 'BURNED IN SUBTITLE'

### dub
- engine: `tts` (tts)
- reason: it is the only engine that declares dub for subtitles input
- chose format = `mp3` (you asked for this)
- chose voice[en] = `` (the engine picks the voice for en itself, preferring its main region's voice; every voice it lists is offered in the choices)
- rejected ocr: cannot do this job: it does not declare dub
- rejected formats-engine: cannot do this job: it does not declare dub
- cost: 131.5 ms per audio second, the median of 3 successful runs (range 117.9 to 172.8).
- status: **ok**, 1610 ms run
- Finished. 6 file(s): 4 checked by Sardoon itself and 2 read back by the engine only.
  - dub_en.wav: the engine read it back; Sardoon did not check what is inside
  - dub_en.mp3: the engine read it back; Sardoon did not check what is inside
  - dub_en.srt: checked by Sardoon itself
  - dub_en.srt: the engine read it back and said, in its own words: parsed 2 cues; sha256:104d61d71865990195c5408f42ca96ac4dd2c1f2626d288673bfc994eecabc05 of 132 bytes
  - dub_en.words.vtt: checked by Sardoon itself
  - dub_en.words.vtt: the engine read it back and said, in its own words: parsed 2 cues; sha256:7cb23a8e5202502df7ee03be3132d5f9853aefd6ba5b0d70ffa82524bb44ad0d of 302 bytes
  - report_en.json: checked by Sardoon itself
  - report_en.json: the engine read it back and said, in its own words: parsed report with 2 cues; sha256:3fe463978353c69f2950b04dd1c1aaf85455350adabf5ebbf8ed779443fb40cf of 3225 bytes
  - report_en.md: checked by Sardoon itself
  - report_en.md: the engine read it back and said, in its own words: read 13 lines of rendered report; sha256:5691a06deca16b431ad7ca7a9e9972d25439e9eb2961d06998775f8c4192705c of 510 bytes
  - `audio` dub_en.wav 228046 bytes, verified=False :: the engine read back: decoded 4750 ms of audio; sha256:0d555f9640920df04e1885df45503b39eb25754d6ec1d38d54a36aa8d63c4233 of 228046 bytes
  - `audio` dub_en.mp3 96525 bytes, verified=False :: the engine read back: decoded 4750 ms of audio; sha256:3039dee097949bfff43591bf44b8f2a9397f5762d5a08b281df599a0da91a2a7 of 96525 bytes
  - `subtitles` dub_en.srt 132 bytes, verified=True :: the engine read back: parsed 2 cues; sha256:104d61d71865990195c5408f42ca96ac4dd2c1f2626d288673bfc994eecabc05 of 132 bytes
  - `subtitles` dub_en.words.vtt 302 bytes, verified=True :: the engine read back: parsed 2 cues; sha256:7cb23a8e5202502df7ee03be3132d5f9853aefd6ba5b0d70ffa82524bb44ad0d of 302 bytes
  - `structured` report_en.json 3225 bytes, verified=True :: the engine read back: parsed report with 2 cues; sha256:3fe463978353c69f2950b04dd1c1aaf85455350adabf5ebbf8ed779443fb40cf of 3225 bytes
  - `text` report_en.md 510 bytes, verified=True :: the engine read back: read 13 lines of rendered report; sha256:5691a06deca16b431ad7ca7a9e9972d25439e9eb2961d06998775f8c4192705c of 510 bytes
  - result document: path /tmp/lo6/dub/job-072602-5-cf759f-045c89cf/en/report_en.json

### media conversion
- engine: `formats-engine` (formats)
- reason: it is the only engine that declares convert for media input
- chose target_format = `mkv` (you asked for this)
- rejected ocr: cannot do this job: it does not declare convert
- rejected tts: cannot do this job: it does not declare convert
- cost: 30 s, the median of 3 successful runs (range 0.03 to 0.03).
- status: **failed**, 171 ms run
- The job failed: output_kind_unknown. the engine returned a 'video' output and its manifest declares ['media', 'report']
  - clip.mkv: failed (the engine returned a 'video' output and its manifest declares ['media', 'report'])
  - `video` clip.mkv 20777 bytes, verified=False :: the engine read back: sha256 bdeb055dc150f4af93b01f9ad22b8b1ff3a5d251c24b394cd6e85f8c9109a5e4, 20777 bytes read back; ('matroska', 'webm') (ready): audio can be decoded
  - result document: document in the result
  - error `output_kind_unknown`: the engine returned a 'video' output and its manifest declares ['media', 'report']

## Nothing written outside the two directories
- engine packages unchanged: yes
- files created outside ['/tmp/ls6', '/tmp/lo6'] while the jobs ran: 0
- engine-declared state files outside the state root: none
