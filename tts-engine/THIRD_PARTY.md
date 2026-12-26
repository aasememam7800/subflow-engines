# Third-party components

The engine itself is proprietary and all rights reserved (see LICENSE). The
components below are not: each keeps its own licence, and each licence keeps
whatever rights it grants you. Versions are the ones this engine was built and
verified against on 26 December 2026.

## Python packages

| package | version tested | licence | used for | what the licence requires |
| --- | --- | --- | --- | --- |
| edge-tts | 7.4.2 | LGPL-3.0-only AND MIT | the only voice provider today (`tts_engine/providers/edge.py` imports it) | LGPL-3.0: ship the licence text and notice, keep the library unmodified and replaceable by the user, and say where to get its source. MIT part: keep the notice |
| numpy | 2.2.6 | BSD-3-Clause | PCM handling, envelope analysis, mixing | keep the copyright notice and licence text in a distributed package; no source disclosure |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT | pulled in by edge-tts (HTTP/WebSocket client) | keep the licence and NOTICE, state changes if any; no source disclosure |
| certifi | 2026.11.20 | MPL-2.0 | pulled in by edge-tts (CA bundle) | file-level copyleft: keep the licence, publish changes to those files if you modify them |
| tabulate | 0.10.0 | MIT | pulled in by edge-tts | keep the notice |
| typing-extensions | 4.16.0 | PSF-2.0 | pulled in by edge-tts | keep the notice |
| pytest | 9.2.0 | MIT | tests only, not shipped | none in a distributed package |

## External programs

| program | version tested | licence of the build tested | used for | what the licence requires |
| --- | --- | --- | --- | --- |
| ffmpeg | 8.1.3 | GPL-3.0 (the build found here is configured `--enable-gpl --enable-version3 --enable-libx264`, and x264 is GPL-2.0) | decoding, mixing, loudness, muxing; called as a separate process | if you ship the binary: GPL-3.0 covers that binary, you must pass on its source or a written offer, and the licence of the bundle must not forbid what GPL-3.0 grants. If the user installs ffmpeg themselves, no obligation reaches this engine's code |
| ffprobe | 8.1.3 | GPL-3.0 (same build) | reading durations and stream facts | same as ffmpeg |

The engine runs ffmpeg and ffprobe as separate processes and does not link
against their libraries, so their licences attach to those programs, not to the
engine's source. That stays true only while they remain separate executables.

## Voice service

| service | terms | consequence |
| --- | --- | --- |
| Microsoft Edge Read Aloud (the endpoint edge-tts speaks to) | Microsoft service terms; not licensed for commercial redistribution of the audio | development use only. The manifest carries this as `licence.voices[].commercial: false` with a note saying to swap the provider before shipping. A commercial build needs a licensed provider (Azure Speech or similar) behind the same provider interface |

## Licence texts in this archive

The texts themselves ship in `LICENSES/` (see `LICENSES/README.md` for which
file covers which component and where each copy came from): edge-tts's own
licence, LGPL-3.0, GPL-3.0, and the texts of numpy, aiohttp (with the llhttp
parser it bundles), certifi, tabulate and typing-extensions.

## What this means for distribution, in three cases

1. **Source handed to a client under contract.** No third-party obligation
   changes the engine's own terms; ship this file, LICENSE, and the licence texts
   of the packages in the table above.
2. **A wheel or bundle that includes the Python packages.** edge-tts is
   LGPL-3.0-only, so the bundle must include its licence text, must not modify
   it, and must let the user replace it (a normal pip-installed dependency
   satisfies that). The engine's own files stay proprietary: LGPL-3.0 does not
   reach them as long as edge-tts is an unmodified, replaceable library.
3. **A bundle that includes ffmpeg.** The ffmpeg build found here is GPL-3.0.
   Shipping that binary pulls GPL-3.0 obligations onto the binary and requires
   source or a written offer, and the bundle's own terms cannot add restrictions
   on top of GPL-3.0 for that binary. Two ways out: ship no ffmpeg and require it
   on the machine, or ship an LGPL-only ffmpeg build (no `--enable-gpl`, no
   x264/x265) and check that every codec the engine uses is in that build.

Nothing in this file is legal advice, and the LGPL-3.0 and GPL-3.0 cases above
are worth a lawyer's read before the first sale.
