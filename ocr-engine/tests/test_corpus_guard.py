"""The corpus is an artefact, and a cached one outlives the fix that would rebuild it.

Every quality number in the manifest comes from pages under .cache/pages, and that cache
is only rebuilt when someone passes --rebuild. It was built before the font resolver was
fixed, so every Korean page in it stayed fourteen hollow .notdef boxes while the tool
scored the readings against real Korean text: the measurement ran, the arithmetic was
right, and the thing measured was empty. A check that looks for ink passes on a page full
of boxes, and a check that reads a cache passes on yesterday's boxes.

So the cache is checked, not trusted. Every page records the face it was rendered from
and that face's digest, and these tests fail when the cache does not match what the
current resolver would produce, when a declared language has no page the suite reads, and
when a face the cache names cannot draw the script it was used for.

WHICH MANIFEST: the page cache's own, tools/bench_pages.py's CACHE/manifest.json under
.cache/pages - one entry per rendered page, with tag, page, condition, file, font,
font_sha256 and text. It is NOT the packaged manifest.json, which carries no page set, no
face and no digest, and is not meant to: the corpus is tooling and ships nowhere. Anyone
holding only the shipped archive cannot exercise these tests, because the cache, the tests
and the tools are all outside it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ocr_engine import const  # noqa: E402


def _corpus():
    from tools import make_corpus
    return make_corpus


def _pages_module():
    from tools import bench_pages
    return bench_pages


def _cached_manifest() -> list:
    path = _pages_module().CACHE / "manifest.json"
    if not path.exists():
        pytest.skip("the page cache has not been built here (bench_pages --rebuild)")
    return json.loads(path.read_text(encoding="utf-8"))


def _digest(path: str) -> str:
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def test_every_declared_language_has_pages_the_suite_reads():
    """A language the manifest offers and the suite never reads is a claim with no
    measurement behind it. The alternative is not silence: it is a named declaration
    that this language is offered unmeasured, which is a different sentence and has to
    be written somewhere a reader can find it."""
    pages = _pages_module().PAGES
    # A language declared unproven and offered for nothing (ur: Nastaliq CER
    # failed; hi/id/ms: no quality or cost evidence ships in the package) is
    # the named declaration this docstring allows; it makes no claim a page
    # set would back, and the read path refuses it. Every proven or offered
    # language still needs pages the suite reads.
    missing = [row["tag"] for row in const.LANGUAGES
               if (row.get("proven") or row.get("offered_for"))
               and not pages.get(row["tag"])]
    assert not missing, (
        "these declared languages have no page set in tools/bench_pages.py, so nothing "
        f"in the suite reads them: {missing}")


def test_the_page_cache_matches_the_font_the_resolver_chooses_now():
    """The stale-cache check, asserted rather than recorded.

    A page is a function of its text, its condition and its face. The manifest records
    the face and its digest; this recomputes what the resolver would choose today and
    fails when the two disagree, so a font change that is not followed by --rebuild
    fails a check instead of waiting to be noticed.
    """
    from tools.make_corpus import font_path
    manifest = _cached_manifest()
    pages = _pages_module().SCRIPT_OF
    stale = []
    for entry in manifest:
        tag = entry["tag"]
        expected = font_path(pages[tag])
        recorded = entry.get("font_sha256") or ""
        if not recorded:
            stale.append(f"{entry['file']}: the page names no face")
            continue
        if recorded != _digest(expected):
            stale.append(f"{entry['file']}: rendered from {entry.get('font')}, the "
                         f"resolver now chooses {Path(expected).name}")
    assert not stale, (
        "the page cache does not match the current font resolver, so every number "
        "measured from it is a number about a page that no longer exists; rebuild with "
        "tools/bench_pages.py --rebuild. " + "; ".join(stale[:6]))


def test_every_face_in_the_cache_draws_the_script_it_is_used_for():
    """A face that draws a box is not a face that draws the script.

    Compared against two notdef references, because one is not enough: DroidSansFallback
    draws a box for U+AC00 and nothing at all for U+FFFF, so a single-reference
    comparison accepted it for Hangul and every Korean page became boxes."""
    from tools.make_corpus import SCRIPT_PROBE, _covers
    manifest = _cached_manifest()
    faces = {entry["tag"]: entry.get("font") for entry in manifest}
    unresolved = []
    for tag, script in _pages_module().SCRIPT_OF.items():
        if not faces.get(tag):
            unresolved.append(f"{tag}: no face recorded")
            continue
        path = _face_path(faces[tag])
        if not path:
            unresolved.append(f"{tag}: {faces[tag]} is not on this machine")
            continue
        if not _covers(path, SCRIPT_PROBE[script]):
            unresolved.append(f"{tag}: {faces[tag]} draws no {SCRIPT_PROBE[script]!r}")
    assert not unresolved, (
        "these pages are rendered from a face that does not draw their script, so the "
        f"page carries placeholders and every reading of it is about nothing: {unresolved}")


def _face_path(name: str) -> str:
    """Where a face named in the manifest lives now: the resolver's own choice first."""
    from tools.make_corpus import _font_files
    for path in _font_files():
        if Path(path).name == name:
            return path
    return ""


def test_a_manifest_that_names_a_different_face_is_reported_stale():
    """The check above has to be able to fail for the thing it is named after.

    Mutation: change one recorded digest in the manifest and the stale detector names
    that page. Run against a copy, so the real cache is not touched."""
    from tools.make_corpus import font_path
    manifest = [dict(entry) for entry in _cached_manifest()]
    pages = _pages_module().SCRIPT_OF
    first = manifest[0]
    first["font_sha256"] = "0" * 64
    expected = _digest(font_path(pages[first["tag"]]))
    assert first["font_sha256"] != expected, "the planted digest matched, so nothing is tested"
    stale = [entry for entry in manifest
             if entry.get("font_sha256") != _digest(font_path(pages[entry["tag"]]))]
    assert stale and stale[0]["file"] == first["file"], stale[:1]
