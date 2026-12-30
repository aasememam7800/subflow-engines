"""Identify a font so another machine can obtain the same bytes.

A font named by path is identified only on the machine that made the record: the
path does not resolve elsewhere, and a reader who runs the same check on a
different build of the same family gets a different answer without being told.
This reads the font's own name table and hashes the file, so the record names
the family, the style, the version and the exact bytes - and says where the
bytes come from - instead of where they happened to sit.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from fontTools.ttLib import TTFont

# Where the bytes come from, by family. A reader who has a different source for
# the same family and version can still compare the digest and know.
SOURCES = {
    "Noto Sans Arabic": "Noto fonts, upstream notofonts.github.io; packaged by Debian "
                        "as fonts-noto-core",
    "DejaVu Sans": "DejaVu fonts, upstream dejavu-fonts.github.io; packaged by Debian "
                   "as fonts-dejavu-core",
}


def _name(font: TTFont, name_id: int) -> str | None:
    for record in font["name"].names:
        if record.nameID == name_id and record.platformID == 3:
            return record.toUnicode()
    return None


def _short_version(raw: str | None) -> str | None:
    """The version a reader can match on: 'Version 2.005; ttfautohint ...' -> '2.005'."""
    if not raw:
        return None
    body = raw.split(";")[0].strip()
    return body[len("Version "):] if body.startswith("Version ") else body


def identify(path: str) -> dict:
    font = TTFont(path)
    family = _name(font, 1)
    return {
        "family": family,
        "style": _name(font, 2),
        "version": _short_version(_name(font, 5)),
        "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "source": SOURCES.get(family or "", "unknown upstream; the digest is the identity"),
    }
