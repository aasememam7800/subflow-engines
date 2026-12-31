"""Loading one engine package and calling the three contract calls on it.

The gate never assumes how an engine was written. It finds the importable
package, resolves the factory the manifest declares, and adapts only where a
signature differs - recording every adaptation, because a signature that does
not match the contract is itself a finding.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import inspect
import json
import os
import socket
import sys
import tempfile
import traceback


class LoadError(RuntimeError):
    pass


@contextlib.contextmanager
def in_directory(path: str):
    previous = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


@contextlib.contextmanager
def no_network():
    """Answer without a network: every outbound connection raises."""
    original = (socket.socket.connect, socket.create_connection, socket.getaddrinfo)

    def refuse(*args, **kwargs):
        raise OSError("network disabled by the conformance gate")

    socket.socket.connect = refuse
    socket.create_connection = refuse
    socket.getaddrinfo = refuse
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection, socket.getaddrinfo = original


def find_package_root(path: str):
    """The directory that must go on sys.path, and the importable package in it."""
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise LoadError(f"{path} is not a directory")
    if os.path.exists(os.path.join(path, "__init__.py")):
        return os.path.dirname(path), os.path.basename(path)
    candidates = []
    for name in sorted(os.listdir(path)):
        child = os.path.join(path, name)
        if (os.path.isdir(child) and os.path.exists(os.path.join(child, "__init__.py"))
                and not name.startswith(".") and name not in ("tests", "test")):
            files = sum(1 for _, _, fs in os.walk(child) for f in fs if f.endswith(".py"))
            candidates.append((files, name))
    if not candidates:
        raise LoadError(f"no importable package (a directory with __init__.py) in {path}")
    candidates.sort(reverse=True)
    return path, candidates[0][1]


def resolve_factory(module, dotted: str):
    node = module
    for part in dotted.split("."):
        node = getattr(node, part)
    return node


def _accepts(func, name: str) -> bool:
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    return name in parameters or any(p.kind == p.VAR_KEYWORD
                                     for p in parameters.values())


def _call_adapted(func, kwargs: dict, attempts: list):
    """Call func with the keyword the contract names, else the engine's name."""
    tried = []
    for name, value in kwargs.items():
        if _accepts(func, name):
            tried.append((name, value))
    if tried:
        names = [n for n, _ in tried]
        attempts.append({"called_with": names})
        return func(**dict(tried))
    attempts.append({"called_with": [], "note": "no matching keyword"})
    return func()


class Engine:
    """One loaded engine: its package, its object, and how it was reached."""

    def __init__(self, path: str, engine_id: str | None = None,
                 no_state_kwargs: bool = False):
        self.no_state_kwargs = no_state_kwargs
        self.path = os.path.abspath(path)
        self.id = engine_id or os.path.basename(self.path.rstrip("/"))
        self.root, self.package = find_package_root(self.path)
        self.module = None
        self.object = None
        self.factory_path = ""
        self.attempts = []
        self.adaptations = []
        self.load_error = ""
        self.last_error = ""
        self.constructed_with = {}
        self._import()

    # -- discovery ------------------------------------------------------
    def _import(self):
        if self.root not in sys.path:
            sys.path.insert(0, self.root)
        errors = []
        for module_name in (f"{self.package}.contract", f"{self.package}.api",
                            self.package):
            try:
                with in_directory(self.path):
                    module = importlib.import_module(module_name)
            except Exception:
                errors.append(f"{module_name}: {traceback.format_exc(limit=3)}")
                continue
            for factory in ("engine", "Engine.load", "Engine", "create_engine",
                            "load", "Engine.create"):
                try:
                    node = resolve_factory(module, factory)
                except AttributeError:
                    continue
                if not callable(node):
                    continue
                try:
                    with in_directory(self.path):
                        obj = self._construct(node, module_name, factory)
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    self.last_error = message
                    self.attempts.append({"entry": f"{module_name}:{factory}",
                                          "ok": False, "error": message})
                    continue
                doc = None
                try:
                    with in_directory(self.path):
                        doc = obj.manifest()
                except Exception as exc:
                    message = f"manifest() raised {type(exc).__name__}: {exc}"
                    self.last_error = message
                    self.attempts.append({"entry": f"{module_name}:{factory}", "ok": False,
                                          "error": message})
                    continue
                if isinstance(doc, dict) and doc.get("id"):
                    self.module, self.object = module, obj
                    self.factory_path = f"{module_name}:{factory}"
                    self.attempts.append({"entry": self.factory_path, "ok": True})
                    return
            errors.append(f"{module_name}: no working factory")
        self.load_error = self.last_error or "\n".join(errors[-1:]) or \
            "no importable entry point"

    def _network_provider(self) -> str:
        """The online provider the package's own manifest declares, if any.

        Read from the file rather than from the object, because the object is
        what is being constructed and its manifest cannot be asked yet. Contract
        1.5: the app names the provider, so the harness names the one the package
        says is online instead of letting the engine pick one for it.
        """
        try:
            with open(os.path.join(self.path, "manifest.json"), "r",
                      encoding="utf-8") as handle:
                doc = json.load(handle)
        except (OSError, ValueError):
            return ""
        for row in doc.get("providers") or []:
            if isinstance(row, dict) and row.get("id") and row.get("network") is True:
                return str(row["id"])
        return ""

    def _construct(self, factory, module_name: str, factory_name: str):
        attempts = []
        candidates = ([{}] if self.no_state_kwargs else
                      [{"state_path": self.state_path()}, {"state_dir": self.state_dir()},
                       {"store": self.state_dir()}, {}])
        provider = "" if self.no_state_kwargs else self._network_provider()
        if provider:
            # the app chooses the provider and tells the engine at construction;
            # a harness that left it out would be running the engine the way
            # nobody runs it, and the live calls would have nothing to name
            candidates.insert(0, {"state_path": self.state_path(),
                                  "provider_name": provider})
        for kwargs in candidates:
            usable = {k: v for k, v in kwargs.items() if _accepts(factory, k)}
            if kwargs and not usable:
                continue
            try:
                obj = factory(**usable)
            except Exception as exc:
                attempts.append({"kwargs": sorted(usable), "ok": False,
                                 "error": f"{type(exc).__name__}: {exc}"})
                continue
            attempts.append({"kwargs": sorted(usable), "ok": True})
            self.constructed_with = {"entry": f"{module_name}:{factory_name}",
                                     "kwargs": sorted(usable)}
            self.attempts.extend(attempts)
            return obj
        raise LoadError(f"could not construct {module_name}:{factory_name}: "
                        f"{attempts[-1]['error'] if attempts else 'no usable signature'}")

    # -- where state goes ----------------------------------------------
    def _workdir(self) -> str:
        """A fresh state directory for this engine, for this run only.

        The app always tells an engine where its state lives. The gate does the
        same, and then checks that the engine actually wrote there, rather than
        letting one run's measurements leak into the next.
        """
        if getattr(self, "_state_dir", None) is None:
            base = os.environ.get("CONFORMANCE_WORKDIR")
            if base:
                os.makedirs(base, exist_ok=True)
                self._state_dir = tempfile.mkdtemp(prefix=f"state-{self.id}-", dir=base)
            else:
                self._state_dir = tempfile.mkdtemp(prefix=f"gate-state-{self.id}-")
        return self._state_dir

    def state_dir(self) -> str:
        return self._workdir()

    def state_path(self) -> str:
        return os.path.join(self._workdir(), "engine-state.json")

    # -- the three calls ------------------------------------------------
    def manifest(self) -> dict:
        with in_directory(self.path):
            return self.object.manifest()

    def capabilities(self, live=False) -> dict:
        func = self.object.capabilities
        attempts: list = []
        with in_directory(self.path):
            if live:
                return _call_adapted(func, {"live": True}, attempts)
            try:
                return _call_adapted(func, {"live": False}, attempts)
            except TypeError as exc:
                self.adaptations.append(
                    f"capabilities() does not accept live=False ({exc}); called with "
                    f"its own signature {inspect.signature(func)}")
                return func()

    def run(self, job: dict, progress=None, cancel=None) -> dict:
        func = self.object.run
        attempts: list = []
        kwargs = {}
        if progress is not None:
            for name in ("progress", "on_progress", "progress_cb", "callback"):
                if _accepts(func, name):
                    kwargs[name] = progress
                    if name != "progress":
                        self.adaptations.append(
                            f"run() names its progress callback {name!r}, not 'progress'")
                    break
            else:
                self.adaptations.append(
                    "run() does not accept a progress callback, so no progress event "
                    "can reach the app")
        if cancel is not None:
            for name in ("cancel", "cancel_event", "should_cancel"):
                if _accepts(func, name):
                    kwargs[name] = cancel
                    break
            else:
                self.adaptations.append(
                    "run() does not accept a cancel callback, so a running job cannot "
                    "be stopped")
        with in_directory(self.path):
            return func(job, **kwargs)


def snapshot(root: str, skip=(".git", "__pycache__", ".pytest_cache")) -> dict:
    """Every file under the package directory: size and content hash."""
    out = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in files:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root)
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError as exc:
                out[rel] = {"error": str(exc)}
                continue
            out[rel] = {"bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest()}
    return out


def diff_snapshots(before: dict, after: dict) -> dict:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(name for name in set(before) & set(after)
                     if before[name].get("sha256") != after[name].get("sha256"))
    return {"added": added, "changed": changed, "removed": removed}


def dump(obj) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False)
