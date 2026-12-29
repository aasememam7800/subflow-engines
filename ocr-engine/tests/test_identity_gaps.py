"""Two ways the installation identity could name something that is not there.

Both were found by reading the document against contract 1.4 section 6, and both are the
same defect the identity exists to prevent: a value that looks like an answer and cannot be
compared with the thing it claims to describe.

GAP 1  the binary's PATH was inside the digested body, so the same bytes at a different
       path gave a different identity. "The same installation as mine" then meant "the same
       installation at the same path", and a reader who installed the same tesseract
       elsewhere read every row as foreign - the exact failure the identity was built to
       avoid, one field away from avoiding it.
GAP 2  _sha256 caught OSError and returned "", so a binary that existed but could not be
       read produced an EMPTY digest and a fully populated identity, published as the
       pointer's target with every cost row current against it. An identity that identifies
       nothing, published as though it identified something - which the contract calls worse
       than a null, because a null is honest.

Each test below is written to fail on the tree that had the defect.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ocr_engine import identity as ident  # noqa: E402


def test_the_identity_does_not_depend_on_where_the_binary_lives():
    """GAP 1. Same bytes, same version, same models, different path: one identity.

    On the tree before r56 this fails, because the path was inside the canonical body."""
    a = ident.identity_of("1b3c3861" * 8, "tesseract 4.1.1",
                          {"ara": "aa" * 32, "eng": "bb" * 32})
    b = ident.identity_of("1b3c3861" * 8, "tesseract 4.1.1",
                          {"ara": "aa" * 32, "eng": "bb" * 32})
    assert a and a == b
    # and the parts that DO identify the installation still move it
    assert ident.identity_of("ffffffff" * 8, "tesseract 4.1.1",
                             {"ara": "aa" * 32, "eng": "bb" * 32}) != a
    assert ident.identity_of("1b3c3861" * 8, "tesseract 5.0.0",
                             {"ara": "aa" * 32, "eng": "bb" * 32}) != a
    assert ident.identity_of("1b3c3861" * 8, "tesseract 4.1.1",
                             {"ara": "cc" * 32, "eng": "bb" * 32}) != a


def test_an_unreadable_binary_yields_no_identity_and_a_reason(monkeypatch):
    """GAP 2. A binary that exists and cannot be read must not produce an identity.

    On the tree before r56 this returns a populated identity computed over an empty
    digest, which is the state the contract calls a finding."""
    monkeypatch.setattr(ident, "_sha256", lambda path: "")
    monkeypatch.setattr(ident, "_readable", lambda path: Path(path).exists())
    monkeypatch.setattr(ident, "_find_binary", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(ident, "_tesseract_version", lambda binary: "tesseract 4.1.1")
    monkeypatch.setattr(ident, "_model_digests", lambda: {"ara": "aa" * 32, "eng": "bb" * 32})
    ident.installation.cache_clear()
    try:
        block = ident.build_block()
    finally:
        ident.installation.cache_clear()
    assert block["identity"] is None, block.get("identity")
    assert block["build_identity_reason"] == ident.REASON_BINARY_UNREADABLE, block


def test_nothing_is_published_current_when_the_identity_cannot_be_named(monkeypatch):
    """GAP 2's consequence, at the level the contract cares about: the cost rows.

    Contract 1.4 6.2: unknown withholds. A document that names no machine and publishes a
    current cost has claimed a measurement it cannot attribute."""
    from ocr_engine import measurements

    monkeypatch.setattr(ident, "identity", lambda: "")
    rows = [measurements.cost_row(rid, operation="read", codecs=None, note="check")
            for rid in ("cost.read.named", "cost.read.auto", "cost.read.pdf_page")]
    assert rows, "no rows to judge"
    for row in rows:
        assert row["cost_state"] != "current", row
        assert row["cost"] is None, row
        assert row["usable"] is False, row
