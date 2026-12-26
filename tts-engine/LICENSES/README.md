# Licence texts shipped with this engine

`THIRD_PARTY.md` says which component is under which licence and what that
licence requires. This directory holds the texts themselves, so the deliverable
can be handed over without hunting for them. Each file was copied unmodified
from the package that ships it on the build machine, at the version named in
`THIRD_PARTY.md` (verified 26 December 2026).

| file | covers | source of the copy |
| --- | --- | --- |
| `edge-tts-LICENSE.txt` | edge-tts 7.4.2: LGPL-3.0-only for the library, MIT for its `srt.py` | `edge_tts-7.4.2.dist-info/licenses/LICENSE` |
| `LGPL-3.0.txt` | the GNU Lesser General Public License version 3, which edge-tts is under | the system's copy of the LGPL-3 text |
| `GPL-3.0.txt` | the GNU General Public License version 3: incorporated by reference by LGPL-3.0, and the licence of the ffmpeg build the engine calls | the system's copy of the GPL-3 text |
| `numpy-LICENSE.txt` | numpy 2.2.6, BSD-3-Clause, plus the notices for the code numpy bundles | `numpy-2.2.6.dist-info/LICENSE.txt` |
| `aiohttp-LICENSE.txt` | aiohttp 3.14.5, Apache-2.0 | `aiohttp-3.14.5.dist-info/licenses/LICENSE.txt` |
| `aiohttp-vendor-llhttp-LICENSE.txt` | the llhttp parser bundled inside aiohttp, MIT | `aiohttp-3.14.5.dist-info/licenses/vendor/llhttp/LICENSE` |
| `certifi-LICENSE.txt` | certifi 2026.11.20, MPL-2.0 | `certifi-2026.11.20.dist-info/licenses/LICENSE` |
| `tabulate-LICENSE.txt` | tabulate 0.10.0, MIT | `tabulate-0.10.0.dist-info/licenses/LICENSE` |
| `typing_extensions-LICENSE.txt` | typing-extensions 4.16.0, PSF-2.0 | `typing_extensions-4.16.0.dist-info/licenses/LICENSE` |

## What this archive does not contain

No ffmpeg or ffprobe binary. The engine calls them as separate programs, so
their licence attaches to the copy on the machine that runs the engine, not to
this archive. `GPL-3.0.txt` is here because LGPL-3.0 incorporates it by
reference, and because anyone bundling the GPL-3.0 ffmpeg build found on the
build machine needs the text: shipping that binary means passing on its source
or a written offer, which is the bundler's obligation, not this engine's.

The engine's own files are proprietary (see `../LICENSE`) and are not covered by
any text in this directory.

Nothing here is legal advice.
