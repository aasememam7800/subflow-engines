# Third-party notices — Media Player Engine

This engine's own code is proprietary (see `LICENSE`). It loads the
following third-party runtimes dynamically / by host supply; they are
not vendored in this package, and the host bundle must carry their
licence texts and comply with their terms. — سراج

- **mpv / libmpv** — GPL-2.0-or-later (LGPL-2.1-or-later when built
  with `-Dgpl=false`). Loaded dynamically at runtime directly
  from Python (ctypes); there is no wrapper library of this
  engine's own between Python and libmpv, which does not change
  the licence analysis. libmpv decodes with its own internal
  libraries. The exact licence of the shipped build depends on
  how that build was configured, and the bundle must state
  which. Source: https://github.com/mpv-player/mpv
- **FFmpeg** — the engine carries no FFmpeg copy of its own and
  never searches PATH for one. Probing uses ffprobe from the
  host program's FFmpeg, passed by explicit path; decoding
  inside libmpv uses its bundled libavcodec/libavformat.
  LGPL-2.1-or-later, GPL-2.0-or-later when built with GPL
  components (e.g. libx264/libx265). Codec patent licences
  (H.264/H.265/AAC etc.) are separate from the copyright licence
  and are the distributor's responsibility to assess.
  DRM-protected media is refused, never decrypted.
  Source: https://ffmpeg.org

Package size: this engine's candidate archive is recorded in
`dist/candidate-record.json` (source + Python layer, tens of KB).
The libmpv runtime bundle is tens of MB depending on build
and belongs to the host installer (the host program's FFmpeg
is the host's, shared by explicit path, not duplicated here), ideally an optional consented
download with a pinned hash rather than silent bundling growth —
the owner's standing rule for engine/model size.
