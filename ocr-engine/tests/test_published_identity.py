"""Every measured number the live answer publishes says which machine measured it.

This is a rule that has been right in one object and absent in its neighbour three
times in one day: cost rows carried measured_on, the quality figure beside them did
not, and the app reads the live answer rather than the table. A rule enforced by a
person reading a report survives until the next person, so it is enforced here."""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from ocr_engine import create_engine

HEX64 = re.compile(r"^[0-9a-f]{64}$")
ROOT = Path(__file__).resolve().parent.parent


def _walk(node, where=""):
    if isinstance(node, dict):
        yield where or "<root>", node
        for key, value in node.items():
            yield from _walk(value, f"{where}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f"{where}[{index}]")


def _answer():
    with tempfile.TemporaryDirectory(prefix="published-identity-") as tmp:
        engine = create_engine(state_path=str(Path(tmp) / "state.json"))
        return engine.capabilities(live=False)


def test_every_measured_number_names_the_installation_it_was_measured_on():
    answer = _answer()
    measured = [(where, node) for where, node in _walk(answer)
                if node.get("basis") == "measured" and "value" in node]
    assert measured, "the answer published no measured number at all, so this check saw nothing"
    bare = [f"{where} ({node.get('unit')})" for where, node in measured
            if not isinstance(node.get("measured_on"), dict)
            or not HEX64.match(str(node["measured_on"].get("identity_sha256") or ""))
            or not str(node["measured_on"].get("tesseract") or "").strip()]
    assert not bare, (
        "a measured number published without the installation that measured it - the "
        "identity it names and the binary version it reports - in the object it sits "
        "on: " + ", ".join(bare))


def test_the_identity_on_a_published_number_is_the_engines_own():
    """Naming an installation is not the same as naming THIS one, and a check that
    accepted any 64 hex characters would pass a table stamped with someone else's."""
    from ocr_engine import measurements
    answer = _answer()
    own = measurements.document_identity()
    if not own:
        return  # the engine cannot name itself here; the gap tests own that case
    def named(node):
        stamp = node.get("measured_on")
        return stamp.get("identity_sha256") if isinstance(stamp, dict) else stamp

    wrong = [where for where, node in _walk(answer)
             if node.get("basis") == "measured" and named(node) not in (None, own)]
    assert not wrong, f"published numbers naming another installation: {wrong}"


def test_the_shipped_manifest_names_only_the_identity_the_package_declares():
    """A manifest that ships a number taken on another installation must fail loudly.

    Today every record in measurements.json carries the current name, because migrate()
    rewrites the earlier names of this installation to it, so the shipped manifest names
    one digest and it is the package's own. That invariant is held by a mechanism in the
    table and nothing asserted it at the output - this does, because an invariant enforced
    only where it is produced is an invariant nobody checks.

    If this fires, an earlier name has reached a manifest. That is not automatically
    wrong - the two names may be one machine - but then the document needs a map of the
    installations it uses, saying which names are one installation, and that map should be
    built against the case this test found rather than against a hypothetical one. The
    only place an earlier digest is allowed to appear today is measurements.json's
    re_stamped.measured_under, beside the sentence that says the two names are one
    installation.
    """
    from ocr_engine import measurements
    own = measurements.document_identity()
    if not own:
        return  # the engine cannot name itself here; the gap tests own that case
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    found = [(where, node["measured_on"]["identity_sha256"])
             for where, node in _walk(manifest)
             if isinstance(node.get("measured_on"), dict)]
    assert found, ("the shipped manifest carries no measured_on record at all, so this "
                   "check saw nothing")
    wrong = [f"{where} names {digest}" for where, digest in found if digest != own]
    assert not wrong, (
        "a shipped manifest naming an installation that is not the one the package "
        f"declares ({own}): " + ", ".join(wrong))
