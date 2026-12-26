"""Which contract versions the gate judges against, asked rather than assumed.

The gate used to compare an engine's `contract_version` with its own constant. That
is a gate that trusts a number it did not ask for: the day the app-side layer reads
a second version, the gate and the layer disagree, and the gate is the one that is
wrong, because the layer is what runs on a user's machine.

So the set is resolved, in this order, and the report names which source answered:

1. `--contract-versions 1.3,1.4` on the command line;
2. the integration layer, when it is importable: `link.supported_contract_versions`
   and `link.implemented_contract_version`;
There is no third source. A gate that resolved its own set when nobody answered
would be green on a machine where the layer was never installed, which is the
defect this replaces: without a flag or a layer, the gate cannot judge and says so.
"""
from __future__ import annotations

import importlib

from . import spec


def _pairs(values) -> list:
    out = []
    for value in values or []:
        if not isinstance(value, str):
            continue
        parts = value.strip().split(".")
        if len(parts) == 2 and all(part.isdigit() for part in parts):
            out.append((int(parts[0]), int(parts[1])))
    return out


def resolve(override=None) -> dict:
    """The supported versions, the implemented one, and where they came from."""
    if isinstance(override, str):
        override = [part for part in override.replace(",", " ").split() if part]
    if override:
        pairs = _pairs(override)
        bad = [part for part in override if not pair(part)]
        if bad:
            # one unreadable element is enough: silently judging against the rest
            # would judge a set nobody asked for
            return {"available": False, "versions": [], "implemented": None,
                    "source": f"--contract-versions was given as {override!r}, and "
                              f"{', '.join(repr(b) for b in bad)} is not a dotted "
                              f"two-integer version; nothing was judged",
                    "asked_layer": False, "declared": []}
        if not pairs:
            # a flag that was given and cannot be read is refused: falling through to
            # the layer here would judge against a set nobody asked for
            return {"available": False, "versions": [], "implemented": None,
                    "source": f"--contract-versions was given as {override!r}, which "
                              f"is not a list of dotted two-integer versions; nothing "
                              f"was judged",
                    "asked_layer": False, "declared": []}
        if pairs:
            return {"available": True, "versions": pairs, "implemented": pairs[-1],
                    "source": "told by --contract-versions, so the layer was NOT "
                              "consulted and has not confirmed it agrees",
                    "asked_layer": False,
                    "declared": [str(v[0]) + "." + str(v[1]) for v in pairs]}
    try:
        layer = importlib.import_module("link")
    except Exception as exc:                      # not importable is a fact, not a fault
        layer, why = None, f"{type(exc).__name__}: {exc}"
    else:
        why = ""
    if layer is not None and not _is_the_layer(layer):
        # a module called link is not the layer. Without this, a two-line link.py on
        # sys.path satisfies the no-fallback rule and the report claims the layer
        # answered, which is the false green this whole change exists to remove.
        why = (f"a module named link is importable but is not the integration layer: "
               f"it has no supported_contract_versions, implemented_contract_version "
               f"and below_implemented_contract()")
        layer = None
    if layer is not None:
        versions = _pairs(getattr(layer, "supported_contract_versions", ()) or ())
        implemented = _pairs([getattr(layer, "implemented_contract_version", "") or ""])
        if versions:
            return {"available": True, "versions": versions,
                    "implemented": implemented[0] if implemented else versions[-1],
                    "source": "asked the integration layer (link)",
                    "asked_layer": True,
                    "declared": [str(v[0]) + "." + str(v[1]) for v in versions]}
        why = "link is importable but declares no supported_contract_versions"
    return {"available": False, "versions": [], "implemented": None,
            "source": f"no contract set: the layer could not be asked ({why}) and no "
                      f"--contract-versions was given",
            "asked_layer": False, "declared": []}


def _is_the_layer(module) -> bool:
    """Only the real layer has these three: the set, the implemented version, and
    the function that decides what follows an older contract."""
    return (isinstance(getattr(module, "supported_contract_versions", None), (list, tuple))
            and isinstance(getattr(module, "implemented_contract_version", None), str)
            and callable(getattr(module, "below_implemented_contract", None)))


def pair(value):
    """A contract version string as two integers, or None."""
    parts = str(value or "").strip().split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1])


def behind_the_gate(resolved: dict) -> str:
    """Is the runtime ahead of the gate? Then nothing the gate passes is what runs."""
    known = [pair(v) for v in spec.SUPPORTED_CONTRACT_VERSIONS]
    known = [k for k in known if k]
    if not resolved.get("available") or not known:
        return ""
    newest = max(known)
    implemented = resolved.get("implemented")
    ahead = [v for v in (resolved.get("versions") or []) if v and v > newest]
    if ahead or (implemented and implemented > newest):
        return (f"the runtime is ahead of the gate: it reads "
                f"{resolved.get('declared')} and implements "
                f"{implemented[0]}.{implemented[1]}, and this gate implements "
                f"{spec.SUPPORTED_CONTRACT_VERSIONS[-1]}; nothing it passes is what "
                f"the app will run")
    return ""


def below(value, resolved: dict) -> bool:
    """Does this version follow an older contract than the layer implements?"""
    here = pair(value)
    return bool(here and resolved.get("implemented") and here < resolved["implemented"])
