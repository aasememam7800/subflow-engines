"""The measurements shipped beside the manifest, and the envelopes built from them.

Every row answers two questions and carries two fields for them, because they are not
the same question: `measured_on` names the installation that took the numbers, and
`status` says what the numbers are evidence of. A reader answers "is this my machine"
by recomputing the identity from its own tesseract binary and the models the package
ships, and answers "what did this row measure" from the row itself.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

from . import envelope
from .const import ENVELOPE_DAYS, MIN_SAMPLES

MEASUREMENTS_FILE = "measurements.json"
# The same file as a PACKAGE-RELATIVE path, which is what a citation has to be: a
# sample_ref is resolved against the shipped set by path, so a bare basename is a
# citation a reader of the archive cannot follow even when the file is sitting in it.
MEASUREMENTS_REF = "ocr_engine/measurements.json"

# What a row's status says about the work behind it, and nothing about the reader:
#   verified    a verified measurement, and the manifest publishes it as a cost row
#   supporting  a verified measurement that backs something else - a limit, a quality
#               figure, a size - and no cost row
#   unverified  no verified measurement; nothing is published from this row
# The words are the row's own claim. Whether the claim is true of THIS reader is the
# separate question `measured_on` answers, and no reader trusts a status over its own
# arithmetic.
STATUS_VERIFIED = "verified"
STATUS_SUPPORTING = "supporting"
STATUS_UNVERIFIED = "unverified"
STATUSES = (STATUS_VERIFIED, STATUS_SUPPORTING, STATUS_UNVERIFIED)

# the two fields a gate joins a table row to a published cost row on. A row that
# carries neither cannot be judged at all, which is why a missing one raises here
# rather than defaulting to "".
JOIN_FIELDS = ("format", "intent")


@lru_cache(maxsize=1)
def _document() -> dict:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), MEASUREMENTS_FILE)
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def all_records() -> list:
    """Every row, in the order the table carries them."""
    return list(_document()["records"])


def record(record_id: str) -> dict:
    """The row with this id.

    The table is a list of rows, not a mapping: a gate that has to construct a foreign
    table reads rows, and a mapping keyed by id gives it nothing to walk."""
    for row in _document()["records"]:
        if str(row.get("id") or "") == record_id:
            return row
    raise KeyError(f"no measurement record {record_id!r} in {MEASUREMENTS_FILE}")


def values(record_id: str) -> list:
    return [float(v) for v in record(record_id)["values"]]


def median(record_id: str) -> float:
    ordered = sorted(values(record_id))
    middle = len(ordered) // 2
    return (ordered[middle] if len(ordered) % 2 else
            (ordered[middle - 1] + ordered[middle]) / 2)


def newest_recorded_at() -> str | None:
    """The date the numbers in this package were last measured, as a plain date.

    The anchor for an envelope that cites no artefact of its own. It moves when a
    measurement moves, which is the only event that justifies renewing an expiry."""
    dates = [str(rec.get("recorded_at") or "")[:10]
             for rec in _document()["records"]]
    dates = [date for date in dates if date]
    return max(dates) if dates else None


def sample_ref(record_id: str) -> str:
    return f"file:{MEASUREMENTS_REF}#{record_id}"


def document_identity() -> str:
    """The installation this package names for itself, from its own build block."""
    return str((_document().get("build") or {}).get("identity") or "")


def stamp_of(rec: dict) -> str:
    """The installation that took this row's numbers, as the row records it."""
    return str(rec.get("measured_on") or "")


def installation_record(rec: dict) -> dict:
    """The installation that took this row's numbers, as a record and not a sentence.

    The published envelope used to carry a bare digest here, and a sentence in a
    `measured_on_note` beside it for the foreign case. The digest alone told a reader
    that some machine took the number but not which one in any form they could join
    against, and the sentence was prose in a document whose rule is that fields are
    records. This carries both facts as values: the identity the installation names
    itself by, and the binary version it reports. A row measured under an earlier naming
    rule of the same installation carries that name, which is a fact about the row - the
    document's re_stamped block says the two names are one machine.
    """
    build = _document().get("build") or {}
    return {
        "identity_sha256": stamp_of(rec),
        "tesseract": str((build.get("tesseract") or {}).get("version") or ""),
    }


def join_key(rec: dict) -> tuple:
    """The (format, intent) a published cost row is KEYED on - and it is not unique here.

    Ten rows share (image, language_supplied) and nine share (image, read_quality): the
    key groups rows, it does not identify one. The unambiguous join is cost.sample_ref,
    which names the row by id ("file:ocr_engine/measurements.json#cost.read.named.ko"), and that is
    the field a reader or a gate should follow to trace a published cost to the row that
    produced it. This function is kept for the grouping it does provide - which rows a
    given (format, intent) covers - and no caller may treat it as an identity."""
    return tuple(str(rec.get(name) or "") for name in JOIN_FIELDS)


def state_of(rec: dict) -> str:
    """One of current, stale, foreign, unverified - from the row and this reader.

    current     measured on this installation by this engine version
    stale       measured on this installation by another engine version
    foreign     measured on an installation that is not this one
    unverified  no verified measurement, or no installation named at all

    A row that names no installation is unverified rather than foreign: nothing says
    where it came from, so no reader can vouch for it, and the difference between
    "someone else measured this" and "nobody says who measured this" is the sentence
    the reader needs, not a number."""
    from .const import VERSION
    from .identity import identity
    status = str(rec.get("status") or "")
    stamp = stamp_of(rec)
    if status not in (STATUS_VERIFIED, STATUS_SUPPORTING) or not stamp:
        return "unverified"
    if stamp != identity():
        return "foreign"
    if str(rec.get("engine_version") or "") != VERSION:
        return "stale"
    return "current"


def measured_by_this_engine(rec: dict) -> bool:
    """Whether this installation and this engine version produced the row's numbers."""
    return state_of(rec) == "current"


def _state_sentence(state: str, rec: dict) -> str:
    from .const import VERSION
    from .identity import identity
    if state == "stale":
        return (f"measured by engine {rec.get('engine_version')}, not by this one "
                f"({VERSION}): the figure is stale until it is re-measured, so it "
                f"expires at its own date")
    if state == "foreign":
        return (f"measured on installation {stamp_of(rec)[:12]}, not on this one "
                f"({identity()[:12]}): the figure is another machine's number, so it "
                f"expires at its own date")
    if state == "unverified":
        return ("no verified measurement: the row names no installation that took it, "
                "so it expires at its own date")
    return ""


def measured_envelope(record_id: str, unit: str | None = None, *,
                      with_range: bool = False, host: bool = True) -> dict:
    """One measured envelope.

    `host` decides whether the answer describes the machine that is reading it or
    the package that carries it. capabilities() is a live answer and asks the host:
    a row measured on another installation says so there, which is the whole point
    of the stamp. manifest.json ships inside the package and describes the package,
    so it asks with host=False: a file that changes depending on which machine
    regenerated it cannot be the identity of a build, and a reader comparing the
    shipped manifest with a regeneration on their own box would see a difference
    that is about their box, not about the package."""
    from .const import VERSION  # noqa: F401  (kept for the monkeypatch in the tests)
    rec = record(record_id)
    ordered = sorted(float(v) for v in rec["values"])
    if host:
        state = state_of(rec)
    else:
        state = "current" if str(rec.get("status") or "") == STATUS_VERIFIED else "unverified"
    current = state == "current"
    env = envelope.measured(
        median(record_id), unit or rec["unit"],
        sample=((f"one pass: {rec['evidence']}" if rec["n"] == 1
                 else f"median of {rec['n']} ok runs: {rec['evidence']}")
                if current else _state_sentence(state, rec)),
        source=MEASUREMENTS_FILE, sample_ref=sample_ref(record_id),
        measured_at=rec["recorded_at"],
        # the window is the one refresh_after declares, on every row: a zero-day
        # window made the expiry a fact for a foreign row, but it also published a
        # window the contract does not allow, and the row's own sample sentence and
        # measured_on stamp are what say the number is not this installation's
        days=ENVELOPE_DAYS)
    if with_range:
        env["range"] = {"low": ordered[0], "high": ordered[-1]}
    # ONE POLICY, AND IT IS THE SAME OBJECT RULE FOR EVERY MEASURED NUMBER. A number
    # says which installation it was measured on, in the object it sits on, always - not
    # only when it comes from another machine. The rule the record has to meet is that a
    # foreign reader can tell whose machine a figure belongs to; a figure that names its
    # installation only when it is foreign leaves the reader of a current figure with
    # nothing to compare against, and a re-stamp moves the identity under a number
    # without touching it. The note is only for the foreign case, because that is where
    # there is something extra to say.
    env["measured_on"] = installation_record(rec)
    if not current:
        env["note"] = ("this number was measured on the installation named "
                                   "here, not on the one reading it")
    return env


def raw_envelope(record_id: str) -> dict:
    """The worst RAW figure in the row, beside the normalised one.

    A normalised score is a score of what the model PRODUCED, not of what the page
    CONTAINED: it strips what the model did not produce at all, so a model that emits
    almost nothing scores well on what it emitted. zh-Hans measured normalised 0.025
    against raw 0.5306 on pages whose glyphs were broken, and the normalised number was
    the one that read like a quality figure. Both numbers ship, and this is the one that
    can catch a page the model could not read."""
    rec = record(record_id)
    raws = [float(v) for v in rec.get("raw_values") or rec.get("values") or []]
    if not raws:
        raise KeyError(f"{record_id} carries no raw values to publish")
    state = state_of(rec)
    return envelope.measured(
        round(max(raws), 4), "cer",
        sample=(f"worst of {len(raws)} raw character-error readings: {rec['evidence']}"
                if state == "current" else _state_sentence(state, rec)),
        source=MEASUREMENTS_FILE, sample_ref=sample_ref(record_id),
        measured_at=rec["recorded_at"],
        days=ENVELOPE_DAYS)
    env["measured_on"] = installation_record(rec)
    if state != "current":
        env["note"] = ("this number was measured on the installation named "
                                   "here, not on the one reading it")


def _is_expired(expires_at) -> bool:
    """True when an envelope's expires_at is in the past."""
    if not expires_at:
        return False
    import datetime

    text = str(expires_at)
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            when = datetime.datetime.strptime(text, fmt)
        except ValueError:
            continue
        now = datetime.datetime.now(when.tzinfo) if when.tzinfo else datetime.datetime.now()
        return when < now
    return False


def _withheld(rec: dict, *, operation: str, codecs, note: str, state: str) -> dict:
    """A cost row that publishes no number, and says why in the row's own note.

    Contract 1.4 has the shape for this: cost_state `not_measured_here`, usable false,
    cost, tolerance and samples all null, and a note. Marking such a row expired was
    the weaker answer - it kept the number in the document and asked a reader to
    disbelieve it, and a reader that routes on a cost is exactly the reader that will
    not read the flag. A row from another machine is not this machine's number, so it
    is not published as one.
    """
    from .identity import identity
    reason = ("not measured on this installation: the row is stamped "
              f"{stamp_of(rec)[:12] or 'with nothing'} and this installation is "
              f"{identity()[:12]}" if state == "foreign" else
              "no verified measurement on this installation: the row carries no "
              "installation that took it" if state == "unverified" else
              f"not published: {state}")
    # The three cost members stay present and null, which is what c02 asks of a cost
    # row, and the document carries a not_applicable entry for each of them while the
    # rows are withheld: a null with no entry is what c04 refuses.
    return {
        "operation": operation,
        "format": str(rec.get("format") or ""),
        "intent": str(rec.get("intent") or ""),
        "codecs": codecs,
        "cost": None,
        "tolerance": None,
        "samples": None,
        # the stamp the table carries, even when it is not this machine's: a reader
        # comparing two documents needs to see which installation each one names
        "measured_on": stamp_of(rec),
        "expired": False,
        "usable": False,
        "cost_state": "not_measured_here",
        "note": f"{note} ({reason})",
    }


def cost_row(record_id: str, *, operation: str, format: str | None = None,
             intent: str | None = None, codecs, note: str,
             unit: str | None = None) -> dict:
    """One costs[] entry: one envelope, its tolerance, and its sample set.

    `format` and `intent` come from the row, and a caller that passes its own values is
    checked against them: the table is the claim, and two places agreeing by habit is
    how a published cost stops being joinable to the row that measured it."""
    rec = record(record_id)
    for name, given in (("format", format), ("intent", intent)):
        if not str(rec.get(name) or ""):
            raise KeyError(f"{record_id} carries no {name}: a row that cannot be joined "
                           f"to the cost row it publishes is not a measurement table row")
        if given is not None and str(given) != str(rec.get(name)):
            raise ValueError(f"{record_id} measured {name} {rec.get(name)!r} and the "
                             f"caller publishes {given!r}")
    state = state_of(rec)
    if str(rec.get("status") or "") != STATUS_VERIFIED:
        return _withheld(rec, operation=operation, codecs=codecs, note=note,
                         state="unverified")
    if state in ("foreign", "unverified"):
        return _withheld(rec, operation=operation, codecs=codecs, note=note, state=state)
    ordered = sorted(float(v) for v in rec["values"])
    spread = ordered[-1] - ordered[0]
    cost = measured_envelope(record_id, unit, with_range=True)
    tolerance = envelope.derived(round(spread * 0.5, 1), cost["unit"],
                                 derived_from=[f"half the {spread:g} spread of {record_id}"])
    samples = envelope.measured(
        rec["n"], "ok runs", sample=f"the sample set behind {record_id}",
        source=MEASUREMENTS_FILE, sample_ref=sample_ref(record_id),
        measured_at=rec["recorded_at"],
        days=ENVELOPE_DAYS if state == "current" else 0)
    samples["values"] = ordered
    enough = rec["n"] >= MIN_SAMPLES
    stale = state == "stale"
    if stale:
        note = f"{note} ({_state_sentence(state, rec)})"
    expired = stale or _is_expired(rec.get("expires_at")) or _is_expired(cost["expires_at"])
    return {
        "operation": operation,
        "format": str(rec.get("format") or ""),
        "intent": str(rec.get("intent") or ""),
        "codecs": codecs,
        "cost": cost,
        # whose machine measured this row, in the form a reader can recompute
        "measured_on": stamp_of(rec),
        # expiry was a constant False, so a row that expired in March still read
        # current: the field could never become true because nothing compared it
        # with the clock. The rule (docs.py) says an expired envelope is never used
        # as a number.
        "expired": expired,
        "usable": enough and not expired,
        # contract 1.4: an expired envelope carries cost_state 'unknown' and usable
        # false, never a state of its own. 'expired' read better and is refused by the
        # gate's arithmetic, so the state a reader routes on is the one it names.
        "cost_state": ("unknown" if expired else ("current" if enough else "unknown")),
        "note": note,
        "tolerance": tolerance,
        "samples": samples,
    }
