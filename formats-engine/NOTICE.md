# Third-party software

This package ships no third-party source code. Its own code is pure Python
standard library. These are the facts about the programs it uses, listed
separately from the licence in LICENSE because a dependency's terms are a fact
about someone else's code, not a choice about this one.

## FFmpeg (ffmpeg, ffprobe)

The engine invokes the FFmpeg binaries it is pointed at as separate programs,
through the process launcher. It links no FFmpeg library and contains no
FFmpeg code, so FFmpeg's licence governs the FFmpeg build that is distributed
or installed, not this package's own code.

The build this table was measured against reports:

```
ffmpeg version 8.1.3-instinct
configuration: --enable-gpl --enable-version3 --enable-libx264
               --enable-libx265 --enable-libaom --enable-libmp3lame
               --enable-libopus --enable-libvorbis --enable-libvpx
               --enable-libwebp --enable-libass ... (and more)
```

`--enable-gpl` and `--enable-libx264`/`--enable-libx265` make that build
**GPL v3** (x264 and x265 are GPL v2-or-later, and `--enable-version3` selects
GPL v3). What that constrains, named plainly:

- If a copy of FFmpeg is distributed with the product, that copy must be
  distributed under the GPL, with its source offer and licence text, and
  cannot be relicensed as proprietary. This is the one real constraint on the
  distributed package.
- The engine's own code is unaffected: calling a GPL program as a separate
  process is not linking, so the engine stays proprietary.
- A build configured without `--enable-gpl` (LGPL only, no x264/x265) is the
  way to ship a permissively licensed FFmpeg if that ever matters. The table
  this engine measures is per build, so a different build produces its own
  table.

Everything else the engine needs is the Python standard library, under the
Python Software Foundation Licence, which is not distributed with this package
because it is part of the runtime.
