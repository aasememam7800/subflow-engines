"""Which contract versions the gate judges against, asked rather than assumed.

The gate used to compare an engine's `contract_version` with its own constant. That
is a gate that trusts a number it did not ask for: the day the app-side layer reads
a second version, the gate and the layer disagree, and the gate is the one that is
wrong, because the layer is what runs on a user's machine.

So the set is resolved, in this order, and the report names which source answered:

1. `--contract-versions 1.3,1.4` on the command line;
2. the integration layer, named with `--layer` (and `--layer-root` when it has to be
   put on sys.path): `supported_contract_versions` and
   `implemented_contract_version`. The layer declares; the gate compares.
   The layer is imported as a package, because
   the real one (`engine_link.link`) uses relative imports; a fixed top-level name
   like `link` is not a contract the layer agreed to;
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


def _load_layer(spec: str, root: str = ""):
    """Import the layer the run named, as a package, and say what happened.

    The name `link` is not a contract the layer agreed to; it is a name the gate
    assumed. So the layer is named: a dotted module (`engine_link.link`) with an
    optional root to put on sys.path, or the path of a package directory. A single
    `.py` file is refused, because a layer whose own imports are relative cannot be
    imported as a top-level module and pretending otherwise hides the failure.
    """
    import os
    import sys

    spec = (spec or "").strip()
    if not spec:
        return None, "no layer was named"
    root = (root or "").strip()
    looks_like_path = (os.sep in spec or spec.endswith(".py")
                       or os.path.isdir(spec))
    try:
        if looks_like_path:
            path = os.path.abspath(spec)
            if path.endswith(".py"):
                return None, (f"{spec} is a file, not a package: a layer with relative "
                              f"imports has to be imported as a package, so name the "
                              f"package directory or its dotted module")
            if not os.path.isdir(path):
                return None, f"{spec} is neither a directory nor a dotted module name"
            name = os.path.basename(path.rstrip(os.sep))
            if not os.path.exists(os.path.join(path, "__init__.py")):
                return None, (f"{spec} is not a package: it has no __init__.py, so its "
                              f"modules cannot be imported with their relative imports "
                              f"intact")
            if root:
                sys.path.insert(0, os.path.abspath(root))
            sys.path.insert(0, os.path.dirname(path))
            module_name = name
            if os.path.exists(os.path.join(path, "link.py")):
                module_name = f"{name}.link"
        else:
            module_name = spec
            if root:
                sys.path.insert(0, os.path.abspath(root))
        module = importlib.import_module(module_name)
    except Exception as exc:
        return None, (f"importing {spec!r} failed: {type(exc).__name__}: "
                      f"{str(exc).splitlines()[0] if str(exc) else ''}")
    return module, ""


def resolve(override=None, layer: str = "", layer_root: str = "",
            implemented: str = "", channel: str = "--contract-versions") -> dict:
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
                    "source": f"{channel} was given as {override!r}, and "
                              f"{', '.join(repr(b) for b in bad)} is not a dotted "
                              f"two-integer version; nothing was judged",
                    "asked_layer": False, "declared": []}
        stated = pair(implemented) if (implemented or "").strip() else None
        if (implemented or "").strip() and stated is None:
            return {"available": False, "versions": [], "implemented": None,
                    "source": f"--implemented-version was given as {implemented!r}, "
                              f"which is not a dotted two-integer version; nothing was "
                              f"judged",
                    "asked_layer": False, "declared": []}
        if stated is not None and stated not in pairs:
            return {"available": False, "versions": [], "implemented": None,
                    "source": f"--implemented-version {implemented!r} is not one of the "
                              f"versions the run judges against "
                              f"({', '.join(str(p[0]) + '.' + str(p[1]) for p in pairs)}); "
                              f"nothing was judged",
                    "asked_layer": False, "declared": []}
        if pairs and stated is None and len(pairs) > 1:
            # the order of a flag is not a statement about what the runtime implements:
            # reading the last element let 1.3,1.2 switch the below rule off
            return {"available": False, "versions": [], "implemented": None,
                    "source": f"{channel} named {len(pairs)} versions and no "
                              f"--implemented-version: the implemented version is not "
                              f"the order of a list, so say which one it is",
                    "asked_layer": False, "declared": []}
        if pairs:
            chosen = stated or pairs[0]
            return {"available": True, "versions": pairs, "implemented": chosen,
                    "source": f"told by {channel}, so the layer was NOT "
                              "consulted and has not confirmed it agrees",
                    "asked_layer": False,
                    "declared": [str(v[0]) + "." + str(v[1]) for v in pairs]}
    if not (layer or "").strip():
        return {"available": False, "versions": [], "implemented": None,
                "source": "no contract set: no --layer was named and no "
                          "--contract-versions was given, so the gate was not told "
                          "what it judges against",
                "asked_layer": False, "declared": []}
    module, why = _load_layer(layer, layer_root)
    if module is not None and not _is_the_layer(module):
        # the guard holds for a named layer too: naming a module is not the same as
        # naming the layer, and a configurable import is a wider door, not a narrower
        # one, so what comes through it is checked the same way
        why = (f"{layer!r} imported as {getattr(module, '__name__', layer)!r} is not "
               f"the integration layer: the gate looked for module attributes "
               f"supported_contract_versions and implemented_contract_version; "
               f"{_missing_names(module)}")
        module = None
    if module is None:
        return {"available": False, "versions": [], "implemented": None,
                "source": f"no contract set: the layer could not be asked ({why})",
                "asked_layer": False, "declared": []}
    stated_pair = pair(implemented) if (implemented or "").strip() else None
    if (implemented or "").strip() and stated_pair is None:
        return {"available": False, "versions": [], "implemented": None,
                "source": f"--implemented-version was given as {implemented!r} with "
                          f"--layer {layer!r}, which is not a dotted two-integer "
                          f"version; nothing was judged",
                "asked_layer": False, "declared": []}
    declared_versions, declared_implemented, where = _declarations(module)
    versions = _pairs(declared_versions or ())
    from_layer = pair(declared_implemented or "")
    if stated_pair is not None and from_layer is not None and stated_pair != from_layer:
        return {"available": False, "versions": [], "implemented": None,
                "source": f"--implemented-version says "
                          f"{stated_pair[0]}.{stated_pair[1]} and the layer "
                          f"({getattr(module, '__name__', layer)}) declares "
                          f"{from_layer[0]}.{from_layer[1]}; they cannot both be "
                          f"right, so nothing was judged",
                "asked_layer": True, "declared": []}
    implemented = [from_layer] if from_layer else []
    if not versions:
        return {"available": False, "versions": [], "implemented": None,
                "source": f"no contract set: {layer!r} is importable but declares no "
                          f"supported_contract_versions",
                "asked_layer": True, "declared": []}
    if not implemented and len(versions) > 1:
        return {"available": False, "versions": [], "implemented": None,
                "source": f"no contract set: {layer!r} declares "
                          f"{len(versions)} versions and no readable "
                          f"implemented_contract_version, so the implemented version "
                          f"cannot be known",
                "asked_layer": True, "declared": []}
    return {"available": True, "versions": versions,
            "implemented": implemented[0] if implemented else versions[0],
            "source": (f"asked the integration layer "
                       f"({getattr(module, '__name__', layer)} at "
                       f"{getattr(module, '__file__', 'an unknown path')}, {where})"),
            "asked_layer": True,
            "declared": [str(v[0]) + "." + str(v[1]) for v in versions]}


def _declarations(module):
    """The layer's two declarations: module-level lowercase names on the named module.

    That is the surface the layer publishes for a checker (`link.supported_contract_versions`,
    `link.implemented_contract_version`). The uppercase constants in its `contract`
    module and the `EngineLink` properties are the layer's own business; the gate does
    not read them, and it does not construct an `EngineLink` to ask (constructing one
    prepares a state directory).
    """
    versions = getattr(module, "supported_contract_versions", None)
    implemented = getattr(module, "implemented_contract_version", None)
    if isinstance(versions, (list, tuple)) and isinstance(implemented, str):
        return versions, implemented, "module attributes"
    return None, None, ""


def _missing_names(module) -> str:
    """What the gate looked for on the module and did not find."""
    wanted = ("supported_contract_versions", "implemented_contract_version")
    missing = [name for name in wanted if getattr(module, name, None) is None]
    found = [name for name in ("supported_contract_versions",
                               "implemented_contract_version", "contract",
                               "EngineLink", "below_implemented_contract")
             if getattr(module, name, None) is not None]
    return (f"missing {', '.join(missing)}; the module does carry "
            f"{', '.join(found) if found else 'none of the names a layer might use'}")


def _is_the_layer(module) -> bool:
    """The layer's contract surface: the set it reads and the version it implements.

    The gate owns the comparison; the layer only declares. `below_implemented_contract()`
    is not required and not consulted, because the gate judges handles it loaded itself
    and a function kept only as a token would look like policy without being it.
    """
    versions, implemented, _ = _declarations(module)
    return versions is not None and implemented is not None


def older_than_the_gate(resolved: dict) -> str:
    """The set a run was told about, when it is older than what the gate judges."""
    known = [pair(v) for v in spec.SUPPORTED_CONTRACT_VERSIONS]
    known = [k for k in known if k]
    if not resolved.get("available") or not known:
        return ""
    newest = max(known)
    versions = resolved.get("versions") or []
    if versions and max(versions) < min(known):
        return (f"the set this run was told is older than the contract this gate "
                f"judges ({spec.SUPPORTED_CONTRACT_VERSIONS[-1]}): an engine on "
                f"{resolved.get('declared')} passes here, and this gate's own checks "
                f"describe {spec.SUPPORTED_CONTRACT_VERSIONS[-1]}")
    return ""


def pair(value):
    """A contract version string as two integers, or None."""
    parts = str(value or "").strip().split(".")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1])


def behind_the_gate(resolved: dict) -> str:
    """Is the runtime on a different contract from the one this gate judges?

    Ahead: nothing the gate passes is what runs. Behind: the gate's checks describe a
    contract the runtime does not implement, so a 1.2 engine gets 1.3 findings it
    cannot satisfy and a 1.3-shaped engine calling itself 1.2 gets a green it has not
    earned. Both are gate errors; neither is silence.
    """
    known = [pair(v) for v in spec.SUPPORTED_CONTRACT_VERSIONS]
    known = [k for k in known if k]
    if not resolved.get("available") or not known:
        return ""
    newest = max(known)
    implemented = resolved.get("implemented")
    ahead = [v for v in (resolved.get("versions") or []) if v and v > newest]
    unknown = [v for v in (resolved.get("versions") or [])
               if v and v not in known and v < newest]
    if unknown:
        return (f"the runtime reads {resolved.get('declared')}, and this gate has no "
                f"checks for "
                + ", ".join(f"{v[0]}.{v[1]}" for v in unknown)
                + f": it judges {spec.SUPPORTED_CONTRACT_VERSIONS[0]} to "
                  f"{spec.SUPPORTED_CONTRACT_VERSIONS[-1]}, so it refuses rather than "
                  f"judge a contract it does not describe")
    if ahead or (implemented and implemented > newest):
        return (f"the runtime is ahead of the gate: it reads "
                f"{resolved.get('declared')} and implements "
                f"{implemented[0]}.{implemented[1]}, and this gate implements "
                f"{spec.SUPPORTED_CONTRACT_VERSIONS[-1]}; nothing it passes is what "
                f"the app will run")
    # a runtime behind the gate is no longer a gate error: this gate carries the
    # checks for every version it names, so it can judge an older package. The
    # below-implemented finding still applies per engine, from c02.
    return ""


def below(value, resolved: dict) -> bool:
    """Does this version follow an older contract than the layer implements?"""
    here = pair(value)
    return bool(here and resolved.get("implemented") and here < resolved["implemented"])
