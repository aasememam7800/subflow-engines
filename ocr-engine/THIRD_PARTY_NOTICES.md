# Third-party components

These are facts about other people's code, not choices about this engine.

| Component | Version | Licence | How it is used |
| --- | --- | --- | --- |
| Tesseract | 4.1.1 | Apache-2.0 | local binary, called as a process |
| Leptonica (BSD-2-Clause) | 1.82 | Apache-2.0 | linked by Tesseract |
| tessdata_best models | 2026-12 snapshot | Apache-2.0 | language data files |
| FFmpeg | build-dependent | LGPL-2.1+ (GPL if built with GPL parts) | frame sampling |
| pdfium | pinned at build | BSD-3-Clause | PDF pages to images (bundled) |

## Constraints that follow

- **Tesseract and the models** are Apache-2.0 and Leptonica is BSD-2-Clause: shipping them inside
  a proprietary product is allowed, with the licence text and attribution
  included. No effect on the engine's own licence.
- **FFmpeg** must be an LGPL build (no `--enable-gpl` components) if it is
  bundled, and it is safest to call it as a separate process, which is how this
  engine uses it.
- **PDF rendering is pdfium (BSD-3), bundled.** Its version and licence text are
  recorded here when the build pins it. poppler is never shipped inside the
  installer: it is GPL, and GPL inside a proprietary installer puts obligations
  on distribution that have to be met in public, for one capability. If pdfium
  proves unusable on Windows for a named reason, the fallback is poppler as an
  optional external binary the user installs, and PDF support degrades to
  "install this to read PDFs" rather than blocking the build.
- **FFmpeg stays external.** It is required as an external binary, so a GPL
  build can never end up inside the installer; the packaging decision for the
  whole app is recorded separately.

## Python libraries the engine imports

| library | licence | what it is for |
| --- | --- | --- |
| Pillow | MIT-CMU | decoding images and drawing nothing: the engine only reads pixels |
| numpy | BSD-3-Clause | the ink, skew and layout measurements |
| pypdfium2 | Apache-2.0 OR BSD-3-Clause (the PDFium binary inside it is BSD-3-Clause) | rendering PDF pages |

Tesseract 4.1.1 is Apache-2.0 and is run as an external binary; Leptonica, which it
links, is BSD-2-Clause. ffmpeg is LGPL-2.1+ and is never bundled.

## Fonts the tests carry

The test tree carries two fonts so that a drawing test resolves its font from the
package instead of from the machine it runs on. They are not part of the engine and
they are not in the shipped archive; they travel in the development archive and the
review bundle, so their licences travel with them.

| font | file | licence | licence text |
| --- | --- | --- | --- |
| DejaVu Sans | `tests/assets/fonts/DejaVuSans.ttf` | Bitstream Vera / Arev (DejaVu changes are public domain) | `tests/assets/fonts/LICENCE-DejaVu.txt` |
| Noto Sans Arabic | `tests/assets/fonts/NotoSansArabic-Regular.ttf` | SIL Open Font License 1.1 | `tests/assets/fonts/LICENCE-NotoSansArabic.txt` |

Both permit redistribution and modification; neither is modified here. The CJK fonts
the corpus builder can use are not carried: a test that needs one skips by name.
