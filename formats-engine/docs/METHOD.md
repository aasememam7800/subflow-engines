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

All four steps have to pass. A file that is written but does not probe or
decode is recorded as `written_unreadable`, separately from a refusal.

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

The audit writes about 280 short files into `work/` and deletes nothing else.
