# How the numbers are produced

## Everything comes from the build

The engine never carries a list of formats. It asks the binary:

- `ffmpeg -formats` gives every demuxer and muxer, its names and its aliases.
- `ffmpeg -decoders` and `-encoders` give the codecs this build can decode
  and encode, including which ones are experimental.
- `ffmpeg -h demuxer=NAME` and `-h muxer=NAME` give each format's own common
  extensions and its default video, audio and subtitle codecs.

So the table describes one binary. A different FFmpeg build, a different set
of `--enable-` flags, or a Windows build produces a different table, and that
is the point.

## What "verified" means

For every muxer that is not excluded, the audit:

1. builds a real stream with `lavfi` (a 0.4 s tone, a 352x288 25 fps test
   pattern, or a small SRT file),
2. asks the muxer to write it, using the muxer's declared default codec
   first and up to five more encoders this build has,
3. probes the written file,
4. decodes it (to the null muxer for audio and video, to SRT for subtitles).

All four steps have to pass. The probe must also identify the file as the
container that was asked for, using the names the build itself gives that
container and its extension family. A file that is written but does not probe,
does not decode, or identifies as something else is recorded as
`written_unreadable`, separately from a refusal.

Rows are also marked `declared` or not: a declared row is a kind of stream the
muxer itself says it takes, so a failure there is a real limitation of this
build. The audit also tries the subtitle kind on video containers whose help
names no subtitle codec, because mp4 and mov carry subtitle tracks without
saying so; a failure on one of those undeclared rows means the container does
not take that kind, not that the build is broken.

A video row is proven with sound first and only then without it. The codec a
muxer declares is a codec name, not always an encoder name in this build
(matroska declares `vorbis`; the encoder is `libvorbis`), so the audio side of
a video row walks the same encoder candidates an audio row does. A row proven
with `-an` plans a conversion that drops the sound, so a container that can
carry both streams is never recorded as if it could not. Containers that
really cannot hold sound next to video (gif, mjpeg, m4v, h264, obu, image2)
fall back to the video-only row, and that fallback is what the row records.

A row records the encoder that ran, not the name the muxer declared. A codec
name is not always an encoder name: the mp3 muxer declares `mp3` and this
build encodes it with `libmp3lame`, matroska declares video `h264` and the
encoder is `libx264`, and a build that has the AMR encoder encodes `amr_nb`
with `libopencore_amrnb`. FFmpeg accepts the codec name and picks the first
encoder the build registered for that codec, so the audit resolves the name
the same way from the build's own encoder listing - the `(codec x)` suffix it
prints - and runs and records that encoder. When several encoders produce one
codec, a software encoder is preferred over a device backend (`h264_amf`,
`h264_qsv`, `h264_nvenc`, `h264_vaapi` and the like): the audit is proving
that the format can be written and read back, not that a particular device
works, and a build can list a device encoder first that a machine without that
device cannot initialise. A device encoder is still what the row records when
it is the only one the build has for that codec. The saved capability table
keeps
the build's encoder order, because that order is what decides between two
encoders for one codec. Where the listing cannot resolve a name - a build that
prints no `(codec x)` suffix - the audit reads the encoder FFmpeg named for
that stream in the run's own log, so the row records the encoder that ran
either way.

Headerless formats (raw PCM, raw video) cannot be probed without being told
their format, so the read-back retries with `-f <muxer>`; that is recorded as
"probed with format hint". Raw video still needs its dimensions, which the
audit does not know, so it stays `written_unreadable` — correctly.

## What is excluded, and why

Network endpoints (`rtmp`, `rtsp`, `srt` as a protocol, `udp`, `whip`),
playlists and segmenters (`hls`, `dash`, `segment`, `smoothstreaming`),
pipes (`fifo`, `image2pipe`), sinks that keep nothing (`null`), checksum
files (`md5`, `framecrc`, `hash`), metadata files (`ffmetadata`,
`chromaprint`) and `crypto` (needs a key). Writing one local file cannot
prove any of them, so they are reported as excluded with the reason rather
than counted either way.

## Parameters the audit does not search

The audit uses one frame size, one rate and one bitrate per codec, plus the
parameters a codec is known to demand (DV needs 720x576, DNxHD needs a
1080-line raster and a bitrate, MPEG-1 needs 25 fps). Containers that need
something else will fail here and be reported as failed. That is a limit of
the audit, not a verdict on the container.

## Running it for the Windows build

The app ships a Windows FFmpeg build. Its table is not this one. On that
machine:

```
python -m formats_engine.cli --ffmpeg C:\path\ffmpeg.exe --ffprobe C:\path\ffprobe.exe catalog
python -m formats_engine.cli audit --shard 0/4 ...
python -m formats_engine.cli report
```

The audit writes a few hundred short files into `work/` and deletes nothing
else. Count them with `ls work | wc -l` after a run.

## What the non-ASCII test can and cannot catch

`test_a_file_with_an_arabic_title_converts_and_verifies` builds a real file
with an Arabic title tag and converts it, so FFmpeg's own stderr carries bytes
above 0x80. It goes red where the locale cannot map those bytes - cp1252, which
is what a Western-locale Windows machine uses, fails at 0x81. On a Linux box
with a UTF-8 locale it passes whether or not the decode names an encoding,
because the locale and UTF-8 agree there.

So a green run on Linux is not evidence that the decode is safe on Windows. The
test is the defence on the platform the product ships to and only there; the
Windows runner is where it means something.

## Caller obligations

Every job must carry a `job_id` unique to it. The part file a job writes before
it renames into place is named from that id (`stem.part-<job_id>.ext`), so two
concurrent jobs writing one output path must not share an id, and ids that
differ only in punctuation sanitise to the same string and count as shared. The
manifest states this as `limits.job_id_required`.

## Decisions recorded here, not left open

- **Deep truncation threshold is 0.9 of the audio stream's own duration.**
  Below that the full-decode check calls the file damaged. The figure it is
  measured against is the audio stream's duration, including the Matroska,
  WebM and NUT `DURATION` tag, never the container's: a video track that runs
  past the sound is healthy. The container duration is a stand-in only when
  there is no video stream that could outlast the audio. The line is
  deliberately loose because a variable-bitrate file can legitimately decode
  slightly less than its header estimate. A successful decode that produces
  no audio while the header promises duration is always damaged, whatever the
  threshold.
- **The default probe makes one bounded tail seek.** It reads packets near the
  declared audio end without decoding them. It uses the audio stream's duration
  (including Matroska/WebM/NUT `DURATION` tags); it falls back to container
  duration only when no video stream can extend beyond the audio. No
  timestamped tail packets, or a packet timestamp more than 2% of the expected
  duration behind the header (with a 1-second minimum tolerance), is reported
  as truncated. This is a quick large-shortfall check, not proof that all
  packets decode.
- **A subtitle-only file into a container measured with video is refused.**
  The audit proved that shape as video plus subtitle; it never measured a
  subtitle-only mkv, mp4 or mov. The engine's rule is no row means no plan, so
  the refusal stays and the sentence says which measurement is missing. Lifting
  it would mean adding that shape to the audit, not loosening the rule.
- **A full decode remains opt-in.** The default packet-tail seek is a quick
  shortfall check, not proof every packet decodes. `deep=True` decodes the
  stream and compares durations; it reports `damaged` on a failed decode or
  when the 0.9 threshold is crossed.

## What a measurement pass costs, and what it is not

Two numbers, both measured, and they are not interchangeable:

| machine | build | rows in one pass | attempts in one pass | wall clock |
| --- | --- | --- | --- | --- |
| the builder's | ffmpeg 8.1.3-instinct | 348 | 1,620 | 55.2 s |
| the Windows runner's | gyan 9.1 essentials | 358 | not recorded | 186.0 s |

A row is one (container, intent) check. An attempt is one encoder tried for
that row, and a row that needs six candidates is six attempts, so the two
numbers are an order of magnitude apart and are not interchangeable.

`run_all.sh` runs three whole passes spaced apart and merges them, because a
row's samples have to come from different machine states. Three passes is
therefore three of the figures above, not one pass: an earlier note in this
project quoted "about 530 attempts" for a pass, which was the three merged
passes of one run, and the runner has never measured 530 attempts for a single
pass.

The shipped table is a merged record rather than one pass: it carries 463 rows
and 1,735 attempts, where a pass of this build produces 348 rows. The extra
rows are failed rows from an earlier generation of the audit (ac3 subtitle,
apm subtitle, a64 audio and others) that no pass of this build produces any
more. Nothing is published from them - a row is published only when it is
verified - but they are why the table's row count is larger than a pass's.

The engine does not run this pass at launch. A table whose identity matches the
build in front of it is used as it is; on a build the table was not measured
against, nothing is measured at load and each format is measured once, the
first time a job asks for it.
