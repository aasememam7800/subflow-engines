"""The one object the app holds.

    link = EngineLink(engine_dirs=[...], state_root=..., brand=Brand("YourApp"))
    link.discover()
    plan = link.route(Request("dub", {"subtitles": path}, {"languages": [{"tag": "ar"}]}))
    outcome = link.run(plan)

Everything the app needs is here and nothing else is: no engine import, no
engine internal, no engine file read. The layer owns the router, the state
layout, the job workspace and every sentence a person reads.
"""

from __future__ import annotations

import os
from typing import Iterable, Sequence

from . import choices as choices_module
from . import errors, loader, run as run_module, state
from .brand import Brand
from .errors import EngineLinkError
from .loader import EngineHandle, load
from .model import Capability, Plan, Quantity, RunOutcome
from .router import Request, RouteRefused, route


class EngineLink:
    """The app's handle on its engines."""

    def __init__(self, engine_dirs: Sequence[str] | str, state_root: str,
                 brand: Brand, live: bool = False, verify: bool = True):
        if isinstance(engine_dirs, str):
            engine_dirs = [engine_dirs]
        self.engine_dirs = [str(path) for path in engine_dirs or []]
        self.brand = brand
        self.live = bool(live)
        self.verify = bool(verify)
        self.state_root = state.prepare_root(
            self._state_outside_the_engines(state_root))
        self.handles: list[EngineHandle] = []
        self.failures: list[EngineLinkError] = []

    def _state_outside_the_engines(self, state_root: str) -> str:
        """Refuse a state directory that overlaps an engine package, before writing.

        A state directory inside a package would put the app's files beside the
        engine's code, and a package inside the state directory would be a
        directory the app might one day delete. Neither is allowed, and the check
        happens before anything is created.
        """

        root = os.path.abspath(os.path.expanduser(str(state_root or "")))
        for directory in self.engine_dirs:
            package = os.path.abspath(os.path.expanduser(directory))
            if root == package or root.startswith(package + os.sep) \
                    or package.startswith(root + os.sep):
                raise EngineLinkError(
                    f"refusing to keep state at {root!r}: it overlaps the engine "
                    f"package at {package!r}", errors.STATE_INSIDE_ENGINE,
                    path=root, engine=package)
        return state_root

    # -- loading -----------------------------------------------------------
    def discover(self) -> dict[str, EngineHandle]:
        """Load every package. A package that cannot load is reported, not fatal."""

        loaded: dict[str, EngineHandle] = {}
        for directory in self.engine_dirs:
            try:
                handle = load(directory, self.state_root, verify=self.verify)
            except EngineLinkError as exc:
                exc.fields.setdefault("directory", directory)
                self.failures.append(exc)
                continue
            except Exception as exc:              # a package that crashes the loader
                self.failures.append(EngineLinkError(
                    f"{type(exc).__name__}: {exc}", errors.ENTRY_UNIMPORTABLE,
                    directory=directory))
                continue
            if handle.engine_id in loaded:
                self.failures.append(EngineLinkError(
                    f"two packages call themselves {handle.engine_id!r}",
                    errors.MANIFEST_INVALID, directory=directory))
                continue
            if handle.capability_error is not None:
                self.failures.append(handle.capability_error)
            loaded[handle.engine_id] = handle
        self.handles = list(loaded.values())
        return loaded

    def handle(self, engine_id: str) -> EngineHandle:
        for handle in self.handles:
            if handle.engine_id == engine_id:
                return handle
        raise EngineLinkError(f"no loaded engine called {engine_id!r}",
                              errors.MISSING_DIRECTORY, engine=engine_id)

    def info(self, engine_id: str):
        return self.handle(engine_id).info

    def capability(self, engine_id: str, live: bool | None = None) -> Capability:
        return self.handle(engine_id).capability(
            live=self.live if live is None else bool(live))

    def load_sentence(self, handle: EngineHandle) -> str:
        return self.brand.say("engine.loaded", kind=handle.kind, id=handle.engine_id,
                              version=handle.info.version)

    def failure_sentences(self) -> list[str]:
        """One sentence per engine that could not be loaded, for the app to show.

        The detail is the layer's own account of what went wrong; the product
        name is added once, by the sentence, rather than inside every detail.
        """

        return [self.brand.say("engine.load_failed", detail=exc.detail,
                               directory=exc.fields.get("directory", ""))
                for exc in self.failures]

    # -- choices -----------------------------------------------------------
    def choices(self, operation: str, options: dict | None = None,
                engine_id: str | None = None, live: bool | None = None) -> list:
        """Everything that can work for this operation, with its real cost."""

        handles = ([self.handle(engine_id)] if engine_id
                   else [h for h in self.handles
                         if h.info.operation(operation) is not None])
        out = []
        for handle in handles:
            out.extend(choices_module.choices(
                handle, operation, options, live=self.live if live is None else live,
                brand=self.brand))
        return out

    # -- routing and running ----------------------------------------------
    def route(self, request: Request) -> Plan:
        return route(self.handles, request, self.brand)

    def run(self, plan: Plan, progress=None, cancel=None,
            timeout: float | None = None) -> RunOutcome:
        """One job, one lock, one child process, and the layer's own verdict.

        The state directory is shared, so a job holds the state lock for as long
        as it runs: two jobs in one app, or two app instances, cannot write into
        it at the same time. The engine package is fingerprinted when it is
        loaded; if it changed underneath, the job is refused rather than run
        against a manifest that no longer describes the code.
        """

        handle = self.handle(plan.engine_id)
        if handle.fingerprint and handle.fingerprint != loader.fingerprint(handle.directory):
            raise EngineLinkError(
                f"the engine package at {handle.directory!r} changed after it was "
                f"loaded", errors.ENGINE_CHANGED, directory=handle.directory)
        with state.lock(self.state_root):
            return run_module.execute(handle, plan, self.state_root,
                                      progress=progress, cancel=cancel,
                                      timeout=timeout)

    def cleanup(self, outcome: RunOutcome) -> bool:
        """Throw away a failed or cancelled job's working directory.

        A finished job's output belongs to the person; a job that did not finish
        leaves nothing worth keeping, and a directory per attempt is how a disk
        fills up. Returns whether anything was removed.
        """

        import shutil

        if outcome.status == "ok" or not outcome.workspace:
            return False
        if not state._inside(outcome.workspace, self.state_root) and \
                not state._inside(outcome.workspace, os.path.dirname(outcome.workspace)):
            return False
        try:
            shutil.rmtree(outcome.workspace, ignore_errors=False)
        except OSError:
            return False
        return True

    def submit(self, request: Request, progress=None, cancel=None,
               timeout: float | None = None) -> tuple[Plan, RunOutcome]:
        plan = self.route(request)
        return plan, self.run(plan, progress=progress, cancel=cancel, timeout=timeout)

    # -- helpers the app will want ----------------------------------------
    def measure_media(self, path: str) -> Quantity:
        """Ask the engine that reads media what this file is.

        The layer does not parse media itself: it asks the engine whose declared
        operation is exactly that, and reads the duration out of the decision it
        returns. A file it cannot measure leaves the duration unknown.
        """

        try:
            plan, outcome = self.submit(Request(
                operation="probe", inputs={"media": path},
                output_base=os.path.join(self.state_root, "probes")))
        except EngineLinkError:
            return Quantity()
        if outcome.status != "ok" or not isinstance(outcome.report.value, dict):
            return Quantity()
        decision = outcome.report.value.get("decision") or {}
        duration = (decision.get("input") or {}).get("duration")
        try:
            return Quantity(media_seconds=float(duration)) if duration else Quantity()
        except (TypeError, ValueError):
            return Quantity()

    def state_files(self) -> list[str]:
        """Every file the engines wrote under the state directory, for a check."""

        found = []
        for base, _dirs, files in os.walk(self.state_root):
            for name in files:
                found.append(os.path.join(base, name))
        return sorted(found)

    # -- sentences ---------------------------------------------------------
    def outcome_sentence(self, outcome: RunOutcome) -> str:
        brand = self.brand
        if outcome.status == "cancelled":
            return brand.say("job.cancelled", count=len(outcome.outputs))
        if outcome.status == "failed":
            first = outcome.errors[0] if outcome.errors else None
            code = first.code if first else "failed"
            detail = first.detail if first else ""
            if code == errors.RESULT_DOCUMENT_MISSING:
                return brand.say("job.no_result_document")
            return brand.say("job.failed", code=code, detail=detail)
        bad = [o for o in outcome.outputs if o.verification == "failed"]
        if bad:
            return brand.say("job.unverified", count=len(bad),
                             detail="; ".join(o.problem or o.file_name for o in bad))
        if not outcome.outputs:
            return brand.say("job.ok.no_output")
        checked = sum(1 for o in outcome.outputs if o.verification == "layer")
        engine_only = sum(1 for o in outcome.outputs if o.verification == "engine_only")
        return brand.say("job.ok.counts", total=len(outcome.outputs),
                         checked=checked, engine_only=engine_only)

    def file_sentences(self, outcome: RunOutcome) -> list[str]:
        """One sentence per file: who checked it, and what they found.

        A job is not one verdict: a dub writes audio the layer cannot parse and
        subtitles and a report it can, and the app must be able to say which is
        which, file by file.
        """

        brand = self.brand
        out = []
        for output in outcome.outputs:
            name = output.file_name or output.path or "output"
            if output.verification == "layer":
                out.append(brand.say("job.file.layer", name=name,
                                     detail=output.readback or "the layer's own check"))
            elif output.verification == "engine_only":
                out.append(brand.say("job.file.engine_only", name=name))
            elif output.verification == "partial":
                out.append(brand.say("job.file.partial", name=name))
            else:
                out.append(brand.say("job.file.failed", name=name,
                                     detail=output.problem or "a check did not pass"))
        return out

    def plan_sentence(self, plan: Plan) -> str:
        return self.brand.say("route.chosen", kind=plan.engine_kind, id=plan.engine_id,
                              reason=plan.reason)


__all__ = ["EngineLink", "Request", "RouteRefused", "Brand", "EngineLinkError"]
