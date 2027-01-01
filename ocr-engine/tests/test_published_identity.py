"""Every measured number the live answer publishes says which machine measured it.

This is a rule that has been right in one object and absent in its neighbour three
times in one day: cost rows carried measured_on, the quality figure beside them did
not, and the app reads the live answer rather than the table. A rule enforced by a
person reading a report survives until the next person, so it is enforced here."""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from ocr_engine import create_engine

HEX64 = re.compile(r"^[0-9a-f]{64}$")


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
