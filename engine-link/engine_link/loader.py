"""One loader, three engines.

Given a directory, the loader finds the engine's manifest, finds the way in that
the manifest names, creates the engine with the state directory the app chose,
and hands back an object the app can ask three questions: what are you, what can
you do now, and do this job.

It never imports an engine by name and it never reads an engine's internals. The
one thing it knows about a package is the contract: a manifest, a capability
answer and one run call.

Two of the three packages ship `manifest.json`; one generates its manifest in
code and ships no file. For that one the loader discovers the way in from the
contract surface the package exposes, and records that it had to.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import re
import sys
import tempfile
from typing import Any

from . import binding, contract, errors, state
from .errors import EngineLinkError
from .model import Capability, EngineInfo

MANIFEST_FILE = "manifest.json"
CONTRACT_SURFACE = ("manifest", "capabilities", "run")
FACTORY_NAMES = ("create_engine", "engine", "make_engine")
SUBMODULES = ("", ".contract", ".api", ".engine")
SKIP_PACKAGES = {
    "tests", "test", "tools", "docs", "doc", "data", "reports", "report",
    "work", "build", "dist", "venv", "env", "scripts", "examples", "sample",
    "samples", "bench", "benchmarks",
}


class EngineHandle:
    """A loaded engine: its documents, its state directory, and its run call."""

    def __init__(self, info: EngineInfo, engine: Any, entry: dict, state_dir: str,
                 notes: list[str], capability_error: EngineLinkError | None = None,
                 state_parameter: str | None = None, fingerprint: str = "",
                 files_at_load: tuple[str, ...] = ()):
        self.info = info
        self.engine = engine
        self.entry = entry
        self.state_dir = state_dir
        self.notes = list(notes)
        self.capability_error = capability_error
        self.state_parameter = state_parameter
        self.fingerprint = fingerprint
        # The files the package had when it was loaded, before anything in this
        # process could write beside them. A check about "what the package ships"
        # reads this, not the directory as it stands later.
        self.files_at_load = files_at_load
        self._capability: Capability | None = None
        self._live_capability: Capability | None = None

    # -- identity ---------------------------------------------------------
    @property
    def engine_id(self) -> str:
        return self.info.engine_id

    @property
    def kind(self) -> str:
        return self.info.kind

    @property
    def directory(self) -> str:
        return self.info.directory

    @property
    def contract_version(self) -> str:
        return self.info.contract_version

    @property
    def contract_unknown(self) -> bool:
        """Whether this engine declares a contract version this layer does not read.

        Such a package is loaded and usable, and no contract rule is assessed for
        it: a checker reads this rather than inferring conformance from a run.
        """

        return contract.version_unknown(self.info.contract_version)

    @property
    def below_implemented_contract(self) -> bool:
        """Whether this engine follows a contract older than the layer implements.

        A checker reads this instead of parsing the note: an engine below the
        implemented version is a finding to report, not a pass, unless each
        missing rule is explicitly recorded as not required for that engine.
        """

        return contract.version_is_older(self.info.contract_version)

    # -- capability -------------------------------------------------------
    def capability(self, live: bool = False) -> Capability:
        """What this engine can do right now, and what each answer costs.

        A live query that fails is not a failed engine: the stored answer is
        used and every cost it does not state stays unknown.
        """

        if live:
            if self._live_capability is not None:
                return self._live_capability
            try:
                raw = self._ask(live=True)
                # A malformed live answer is a failed live query, not a crash out
                # of `capability()` and out of `route()`: an engine that answers
                # with a mapping where a list belongs gets the stored answer and
                # a note saying what went wrong.
                self._live_capability = contract.normalize_capability(raw, self.info)
            except Exception as exc:          # EngineLinkError included
                code = getattr(exc, "code", errors.CAPABILITY_FAILED)
                detail = getattr(exc, "detail", f"{type(exc).__name__}: {exc}")
                fallback = self.capability(live=False)
                refusal = _named_refusal(detail)
                if refusal:
                    # Contract 1.4 lets an engine refuse a live refresh by name
                    # instead of answering one - an engine whose probe is entirely
                    # local cannot see a blocked network any other way. That is not
                    # a failure: the engine is available and the snapshot is the
                    # answer. Calling it a failure would send someone to debug a
                    # healthy engine, which is the wrong direction to be wrong in.
                    fallback.live_refusal = refusal
                    stale = ", ".join(self.info.live_volatile or ())
                    fallback.notes.append(
                        f"the engine refused the live refresh ({refusal}); this answer "
                        f"is the snapshot from the last measurement and says live false. "
                        + (f"Distrust only {stale}, which the engine declares "
                           f"live-volatile; everything else in this snapshot is current "
                           f"as of that measurement and is what to use offline. "
                           if stale else
                           "The engine declares nothing live-volatile, so the whole "
                           "snapshot stands as measured. ")
                        + f"The engine's own words: {detail}")
                else:
                    fallback.notes.append(f"live query failed: {code}: {detail}")
                return fallback
            return self._live_capability
        if self._capability is not None:
            return self._capability
        if self.capability_error is not None:
            raise self.capability_error
        raw = self._ask(live=False)
        try:
            capability = contract.normalize_capability(raw, self.info)
        except Exception as exc:              # a document in the wrong shape
            raise EngineLinkError(
                f"the capability answer could not be read: "
                f"{type(exc).__name__}: {exc}", errors.CAPABILITY_FAILED) from exc
        problems = contract.capability_disagreements(capability, self.info)
        if problems:
            # A capability answer that contradicts the manifest is not cached:
            # every ask fails, so the engine cannot quietly become usable.
            raise EngineLinkError(
                "; ".join(f"{p['field']}: capability says {p['capability']!r}, "
                          f"manifest says {p['manifest']!r}" for p in problems),
                errors.CAPABILITY_MISMATCH, problems=problems)
        self._capability = capability
        return capability

    def _ask(self, live: bool) -> dict:
        fn = getattr(self.engine, "capabilities", None)
        if not callable(fn):
            raise EngineLinkError(
                f"the engine at {errors.shown_path(self.directory)} has no capability call",
                errors.CAPABILITY_FAILED)
        try:
            raw = binding.call_with(fn, live=bool(live), store=self.state_dir)
        except Exception as exc:  # an engine that raises is a failed answer
            raise EngineLinkError(
                f"{type(exc).__name__}: {exc}", errors.CAPABILITY_FAILED,
                source="engine") from exc
        if not isinstance(raw, dict):
            raise EngineLinkError(
                f"the capability answer is a {type(raw).__name__}, not a document",
                errors.CAPABILITY_FAILED)
        return raw

    # -- the run ----------------------------------------------------------
    def run(self, job: dict, progress=None, cancel=None, timeout: float | None = None) -> dict:
        """Call the engine's one run entry point. Exceptions are the caller's to report."""

        fn = getattr(self.engine, "run", None)
        if not callable(fn):
            raise EngineLinkError(
                f"the engine at {errors.shown_path(self.directory)} has no run "
                f"call", errors.ENTRY_MISSING)
        kwargs = {"progress": progress, "cancel": cancel}
        if timeout is not None:
            kwargs["timeout"] = timeout
        return binding.call_with(fn, positional=(job,), **kwargs)

    def manifest(self) -> dict:
        return dict(self.info.raw)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"EngineHandle({self.info.engine_id!r}, {self.info.version!r})"


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------

def load(directory: str, state_root: str, verify: bool = True) -> EngineHandle:
    """Load one engine package, or fail with a code the app can show."""

    path = os.path.abspath(os.path.expanduser(str(directory or "")))
    if not path or not os.path.isdir(path):
        raise EngineLinkError(f"no engine package at {errors.shown_path(directory)}",
                              errors.MISSING_DIRECTORY, directory=path)
    notes: list[str] = []
    # Taken before anything is imported or constructed. An engine's import-time
    # code runs in this process, and a snapshot taken after it would make
    # whatever it wrote part of the baseline — which is how a package writes code
    # at import and is never seen to change.
    digest_before = fingerprint(path)
    files_before = files_at_load(path)
    manifest_file = os.path.join(path, MANIFEST_FILE)
    if os.path.exists(manifest_file):
        raw = _read_manifest_file(manifest_file)
        info = _normalize(raw, path, "file")
        entry = dict(info.entry or {})
        engine_state = state.engine_dir(state_root, info.engine_id, path)
        engine, parameter = _construct(info, entry, path, engine_state, notes)
        generated = _generated_manifest(engine, path, notes)
        if generated:
            static, snapshot = contract.manifest_differences(raw, generated)
            if static:
                notes.append(
                    "the manifest file and the engine's own manifest disagree on "
                    + ", ".join(static) + "; the engine's own answer is used")
            if static or snapshot:
                info = _normalize(generated, path, "engine")
                info.manifest_disagreements = list(static)
                info.manifest_snapshot_differences = list(snapshot)
    else:
        entry, engine, raw = _discover(path, notes)
        info = _normalize(raw, path, "engine")
        # the discovery pass built the engine on a throwaway state directory;
        # build it again on the one the app owns.
        engine_state = state.engine_dir(state_root, info.engine_id, path)
        engine, parameter = _construct(info, entry, path, engine_state, notes)

    if not contract.version_well_formed(info.contract_version):
        # A value that is not a version at all is not a package this layer can say
        # anything about: it cannot be read as older, newer or unknown.
        raise EngineLinkError(
            f"the engine's contract_version is '{info.contract_version}', which is "
            f"not a contract version; this layer reads "
            f"{', '.join(contract.SUPPORTED_CONTRACT_VERSIONS)}",
            errors.CONTRACT_VERSION, version=info.contract_version,
            supported=list(contract.SUPPORTED_CONTRACT_VERSIONS),
            implemented=contract.IMPLEMENTED_CONTRACT_VERSION)
    if contract.version_unknown(info.contract_version):
        # A version this build does not read. Loaded, not refused: refusing would
        # make the layer the thing that blocks an engine's next cut, and every
        # engine in circulation was once newer than the layer reading it. Not read
        # as the newest version this build knows either, because that would apply
        # rules nobody declared and call the result conformance. The package is
        # loaded, named, and every contract rule is left unassessed.
        notes.append(
            f"the engine declares contract {info.contract_version}, which this layer "
            f"does not read (it reads "
            f"{', '.join(contract.SUPPORTED_CONTRACT_VERSIONS)}): the package is "
            f"loaded and its contract rules are not assessed, so nothing here says "
            f"it satisfies any contract")
    if contract.version_is_older(info.contract_version):
        # Reachable only when the supported set holds a version older than the
        # implemented one. With one measured version it never runs, and that is
        # honest dead code: it is the mechanism a second entry activates, not a
        # path any shipped engine takes. It is kept because the alternative is a
        # refusal for every engine the layer can still read.
        #
        # Loaded, not refused: a layer that refuses to load cannot report. The
        # note is not a pass — `EngineHandle.below_implemented_contract` carries
        # the fact for a checker, and the rules the engine does not meet come out
        # as conformance findings on every run.
        notes.append(
            f"the engine follows contract {info.contract_version} and this layer "
            f"implements {contract.IMPLEMENTED_CONTRACT_VERSION}: it was loaded, and "
            f"the rules it does not satisfy are reported")
    shipped_bytecode = compiled_files(path)
    if shipped_bytecode:
        info.shipped_bytecode = shipped_bytecode
        notes.append(
            f"the package ships {len(shipped_bytecode)} compiled file(s) outside "
            f"__pycache__ ({', '.join(shipped_bytecode[:3])}"
            f"{', ...' if len(shipped_bytecode) > 3 else ''}): Python writes bytecode "
            f"only into __pycache__, so these are files somebody put there. They are "
            f"part of the identity and shipping them is a finding, not a byproduct")
    handle = EngineHandle(info, engine, entry, engine_state, notes,
                          state_parameter=parameter, fingerprint=digest_before,
                          files_at_load=files_before)
    if verify:
        try:
            handle.capability(live=False)
        except EngineLinkError as exc:
            handle.capability_error = exc
    return handle


def _read_manifest_file(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        raise EngineLinkError(f"{type(exc).__name__}: {exc}",
                              errors.MANIFEST_UNREADABLE, path=path) from exc
    if not isinstance(raw, dict):
        raise EngineLinkError("the manifest is not a JSON object",
                              errors.MANIFEST_UNREADABLE, path=path)
    return raw


def _normalize(raw: dict, directory: str, source: str) -> EngineInfo:
    try:
        return contract.normalize_manifest(raw, directory, source)
    except KeyError as exc:
        raise EngineLinkError(
            f"the manifest is missing {exc.args[0]!r}", errors.MANIFEST_INVALID,
            path=os.path.join(directory, MANIFEST_FILE), field=str(exc.args[0])) from exc
    except ValueError as exc:
        raise EngineLinkError(
            str(exc), errors.MANIFEST_INVALID,
            path=os.path.join(directory, MANIFEST_FILE), field="kind") from exc


def _named_refusal(detail: str) -> str | None:
    """The engine's own code when it refused by name, or None for a plain failure.

    Contract 1.4's live rule allows a refusal with a named code, and the engines
    write it as `<code>: <words>` at the start of the message - `live_probe_local_only`
    on OCR is the one that exists today. The code is matched by shape rather than by
    a list of known names, because a list would go stale the first time an engine
    added one, and a class name at the start (`RuntimeError:`) is not a code: codes
    are lowercase and a type name is not.
    """

    match = re.search(r"\b([a-z][a-z0-9_]{2,}):", str(detail or ""))
    return match.group(1) if match else None


def compiled_files(directory: str) -> tuple[str, ...]:
    """Compiled files the package ships, as POSIX paths relative to its root.

    `__pycache__` is the only place Python writes bytecode, and the only directory a
    build may skip. A `.pyc` or `.pyo` anywhere else was put there by somebody, ships
    with the package, and is part of what the package is. The identity measures it;
    this makes it visible so a checker can refuse it.
    """

    found = []
    for base, dirs, files in os.walk(directory):
        dirs[:] = sorted(name for name in dirs if name not in ("__pycache__", ".git"))
        for name in files:
            if name.endswith((".pyc", ".pyo")):
                found.append(os.path.relpath(os.path.join(base, name), directory)
                             .replace(os.sep, "/"))
    return tuple(sorted(found))


def _generated_manifest(engine: Any, directory: str, notes: list[str]) -> dict | None:
    fn = getattr(engine, "manifest", None)
    if not callable(fn):
        notes.append("the engine exposes no manifest() call, so the file is all there is")
        return None
    try:
        raw = fn()
    except Exception as exc:
        notes.append(f"the engine's own manifest() raised {type(exc).__name__}: {exc}")
        return None
    return raw if isinstance(raw, dict) else None


def _construct(info: EngineInfo, entry: dict, directory: str, engine_state: str,
               notes: list[str]) -> tuple[Any, str | None]:
    """Import the entry the manifest names and create the engine on the app's state."""

    module_name = entry.get("module")
    factory_path = entry.get("factory")
    if not module_name or not factory_path:
        raise EngineLinkError(
            f"the manifest's entry is {entry!r}; both module and factory are needed",
            errors.ENTRY_MISSING, entry=dict(entry))
    try:
        module = _import_engine(directory, str(module_name))
    except Exception as exc:
        raise EngineLinkError(f"{type(exc).__name__}: {exc}", errors.ENTRY_UNIMPORTABLE,
                              source="engine",
                              module=str(module_name)) from exc
    try:
        factory = binding.resolve(module, str(factory_path))
    except AttributeError as exc:
        raise EngineLinkError(f"{module_name} has no {factory_path}",
                              errors.ENTRY_MISSING, entry=dict(entry)) from exc
    if not callable(factory):
        raise EngineLinkError(f"{module_name}.{factory_path} is not callable",
                              errors.ENTRY_MISSING, entry=dict(entry))
    return _call_factory(factory, engine_state, notes)


def _import_engine(directory: str, module_name: str):
    """Import an engine's module under a name of its own.

    Two packages may both call their module `engine`. Importing them by name
    shares one through `sys.modules`, so the second engine would run the first
    engine's code. Each package is imported under an alias derived from its
    directory, with its own search path, and its submodules are imported under
    that alias.
    """

    directory = os.path.abspath(directory)
    top, _, rest = module_name.partition(".")
    package_dir = os.path.join(directory, top)
    existing = sys.modules.get(top)
    if existing is not None and _module_origin(existing) == os.path.realpath(package_dir):
        # This package is already imported from this directory.
        return importlib.import_module(f"{top}.{rest}") if rest else existing
    # The real name when it is free, so a package that imports itself by its own
    # name still works; an alias only when another package already owns the name.
    alias = top if existing is None else (
        f"_engine_link_{hashlib.sha1(directory.encode('utf-8')).hexdigest()[:10]}_{top}")
    if alias not in sys.modules:
        package_dir = os.path.join(directory, top)
        init = os.path.join(package_dir, "__init__.py")
        if os.path.isfile(init):
            spec = importlib.util.spec_from_file_location(
                alias, init, submodule_search_locations=[package_dir])
            module = importlib.util.module_from_spec(spec)
            sys.modules[alias] = module
            spec.loader.exec_module(module)
        else:
            single = os.path.join(directory, top + ".py")
            if not os.path.isfile(single):
                raise ImportError(f"no module {top!r} in {errors.shown_path(directory)}")
            spec = importlib.util.spec_from_file_location(alias, single)
            module = importlib.util.module_from_spec(spec)
            sys.modules[alias] = module
            spec.loader.exec_module(module)
    if not rest:
        return sys.modules[alias]
    return importlib.import_module(f"{alias}.{rest}")


def _module_origin(module: Any) -> str:
    path = getattr(module, "__file__", None)
    if not path:
        paths = list(getattr(module, "__path__", []) or [])
        path = paths[0] if paths else ""
    return os.path.realpath(os.path.dirname(path)) if path.endswith("__init__.py") \
        else os.path.realpath(path)


# The only names the fingerprint skips: things Python writes on import, and
# version control. Everything else in an engine directory is engine content, so
# an engine that writes a cache or a log beside its own code shows up as a
# change — which is the contract violation it is, not a blind spot to tolerate.
#
# The skip is a directory component, never a suffix. `*.pyc` and `*.pyo` used to
# be skipped by extension, which is the door OCR and formats had: a `.pyc` at
# `tools/thing.pyc` is a file the package ships and an engine can load, so
# ignoring it let the fingerprint call a tree unchanged after it changed. Python
# only writes bytecode into `__pycache__`, so the component rule covers what the
# suffix rule was reaching for and nothing more.
#
# `.pytest_cache` used to be here and is not: a package that ships anything under
# that name was invisible to both checks that could see it - the fingerprint called
# the tree unchanged and the coverage check reported nothing. It is not engine
# content, but a package that carries it is carrying files nobody declared, and the
# honest way to keep it out of a package is not to write it (the harness runs pytest
# with the cache provider off), not to look away from it. This skips fewer names
# than CONTRACT.md's table lists, which is the strict direction: a tree that changed
# can never read as unchanged.
IGNORED_NAMES = {"__pycache__", ".git"}


def files_at_load(directory: str) -> tuple[str, ...]:
    """Every file in the package as it was when the layer loaded it, as POSIX paths.

    Taken at the same moment as the fingerprint, before anything is imported and before
    any tool in the process has had a chance to write. A check that judges "the package"
    against the directory as it stands later is judging a tree some other instrument may
    have walked through - and three times in one day a checking tool reported its own
    footprint as a defect in the package it was measuring. This is the record of what
    arrived.
    """

    found = []
    for base, dirs, files in os.walk(directory):
        dirs[:] = sorted(dirs)
        for name in sorted(files):
            found.append(os.path.relpath(os.path.join(base, name), directory)
                         .replace(os.sep, "/"))
    return tuple(sorted(found))


def fingerprint(directory: str) -> str:
    """A fingerprint of an engine package by content, not by name and date.

    A size and a timestamp cannot see a same-length edit with the timestamp
    restored, and they cannot see a deleted file at all. So the digest is over
    the bytes: every file's path and the sha256 of what is in it. The cost is
    reading the package once at load and once per run, which for these packages
    is a few megabytes.

    Every excluded name is a hole an engine could load code from, so the list is
    short and shrinking (`CONTRACT.md` tracks it).
    """

    digest = hashlib.sha256()
    for base, dirs, files in os.walk(directory):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_NAMES)
        for name in sorted(files):
            full = os.path.join(base, name)
            digest.update(os.path.relpath(full, directory).encode("utf-8"))
            digest.update(b"\0")
            digest.update(_file_digest(full).encode("ascii"))
            digest.update(b"\0")
    return digest.hexdigest()


def _file_digest(path: str) -> str:
    """The sha256 of one file, or a marker for one that cannot be read."""

    file_digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while True:
                block = handle.read(1 << 20)
                if not block:
                    break
                file_digest.update(block)
    except OSError:
        return "<unreadable>"
    return file_digest.hexdigest()


def _call_factory(factory: Any, engine_state: str,
                  notes: list[str]) -> tuple[Any, str | None]:
    engine, parameter = _create(factory, engine_state, notes)
    missing = [name for name in CONTRACT_SURFACE if not callable(getattr(engine, name, None))]
    if missing:
        raise EngineLinkError(
            f"the object the entry returned has no {', '.join(missing)}",
            errors.ENTRY_MISSING, entry_missing=missing)
    return engine, parameter


def _create(factory: Any, engine_state: str,
            notes: list[str]) -> tuple[Any, str | None]:
    """Create the engine, giving it the state location in the name it uses.

    The contract allows the parameter to be called `state_dir` or `state_path`
    and one entry takes `**kwargs` and forwards them, so a name that is only
    discovered at call time is tried and the engine's own TypeError is what
    moves on to the next name. No engine id is consulted.
    """

    names = _state_names(factory)
    if not names:
        try:
            engine = factory()
        except Exception as exc:
            raise EngineLinkError(f"{type(exc).__name__}: {exc}",
                                  errors.FACTORY_FAILED, source="engine",
                                  state=engine_state) from exc
        notes.append("the engine's entry takes no state location")
        return engine, None
    last: Exception | None = None
    for name in names:
        try:
            return factory(**{name: engine_state}), name
        except TypeError as exc:
            if "unexpected keyword argument" in str(exc):
                last = exc
                continue
            raise EngineLinkError(f"{type(exc).__name__}: {exc}",
                                  errors.FACTORY_FAILED, source="engine",
                                  state=engine_state) from exc
        except Exception as exc:
            raise EngineLinkError(f"{type(exc).__name__}: {exc}",
                                  errors.FACTORY_FAILED, source="engine",
                                  state=engine_state) from exc
    raise EngineLinkError(f"{type(last).__name__}: {last}", errors.FACTORY_FAILED,
                          source="engine",
                          state=engine_state)


def _state_names(factory: Any) -> list[str]:
    """The state parameter names this entry could take, most likely first."""

    try:
        params = inspect.signature(factory).parameters
    except (TypeError, ValueError):
        return []
    named = [name for name in binding.STATE_PARAMETERS if name in params]
    if named:
        return named
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return list(binding.STATE_PARAMETERS)
    return []


def _discover(directory: str, notes: list[str]) -> tuple[dict, Any, dict]:
    """Find the way in for a package that ships no manifest.json.

    The contract names three shapes of entry (`engine`, `create_engine`, and a
    class with a `load` classmethod), so those are what is looked for, in the
    package the directory holds and in its `contract`, `api` and `engine`
    submodules. A candidate counts only if it produces an object with the three
    contract calls and a manifest.
    """

    packages = _top_level_packages(directory)
    tried: list[str] = []
    for package in packages:
        for suffix in SUBMODULES:
            name = package + suffix
            try:
                module = _import_engine(directory, name)
            except Exception as exc:
                tried.append(f"{name}: {type(exc).__name__}")
                continue
            for factory_name in _factory_names(module):
                tried.append(f"{name}:{factory_name}")
                try:
                    factory = binding.resolve(module, factory_name)
                except AttributeError:
                    continue
                try:
                    engine = _discover_construct(factory)
                except EngineLinkError:
                    continue
                except Exception:
                    continue
                raw = _generated_manifest(engine, directory, [])
                if not raw or not raw.get("id"):
                    continue
                notes.append(
                    f"{os.path.basename(directory)} ships no manifest.json; the way in "
                    f"was found from the contract surface as {name}:{factory_name}")
                return {"module": name, "factory": factory_name}, engine, raw
    raise EngineLinkError(
        f"the package at {errors.shown_path(directory)} has no manifest.json and no contract surface "
        f"was found (tried {', '.join(tried) or 'nothing importable'})",
        errors.NO_MANIFEST, directory=directory, tried=tried)


def _discover_construct(factory: Any) -> Any:
    """Create an engine on a throwaway state directory, only to read its manifest."""

    with tempfile.TemporaryDirectory(prefix="engine-link-discover-") as work:
        engine, _parameter = _create(factory, work, [])
    missing = [name for name in CONTRACT_SURFACE if not callable(getattr(engine, name, None))]
    if missing:
        raise EngineLinkError(f"no {', '.join(missing)}", errors.ENTRY_MISSING)
    return engine


def _top_level_packages(directory: str) -> list[str]:
    found = []
    for name in sorted(os.listdir(directory)):
        full = os.path.join(directory, name)
        if name.startswith(".") or name.startswith("_"):
            continue
        if name in SKIP_PACKAGES:
            continue
        if os.path.isdir(full) and os.path.exists(os.path.join(full, "__init__.py")):
            found.append(name)
        elif name.endswith(".py") and name not in ("setup.py", "conftest.py"):
            found.append(name[:-3])
    return found


def _factory_names(module: Any) -> list[str]:
    names = [name for name in FACTORY_NAMES if callable(getattr(module, name, None))
             and not inspect.isclass(getattr(module, name))]
    for name, value in sorted(vars(module).items()):
        if inspect.isclass(value) and callable(getattr(value, "load", None)):
            names.append(f"{name}.load")
    return names
