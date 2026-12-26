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
import time
from typing import Iterable, Mapping, Sequence

from . import choices as choices_module
from . import contract, errors, jobs, loader, run as run_module, state
from .brand import Brand
from .errors import EngineLinkError
from .loader import EngineHandle, load
from .model import Capability, Plan, Quantity, RunOutcome
from .router import Request, RouteRefused, route


# The interface a checker binds to. A gate handed this layer by module name reads
# these two names off the module, so they are the specification:
# `engine_link.link.supported_contract_versions` and
# `engine_link.link.implemented_contract_version`. They are the same values the
# instance properties return, and both surfaces exist on purpose - a checker that
# imported the module, and an app that already holds an EngineLink.
# The directory that contains this package: the checkout, or the site-packages
# directory. A state root inside it is refused, because run state must not land
# beside the layer's own code.
PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

supported_contract_versions = contract.SUPPORTED_CONTRACT_VERSIONS
implemented_contract_version = contract.IMPLEMENTED_CONTRACT_VERSION


class EngineLink:
    """The app's handle on its engines."""

    def __init__(self, engine_dirs: Sequence[str] | str, state_root: str,
                 brand: Brand, live: bool = False, verify: bool = True,
                 slot_rule: str = "report"):
        if isinstance(engine_dirs, str):
            engine_dirs = [engine_dirs]
        self.engine_dirs = [str(path) for path in engine_dirs or []]
        self.brand = brand
        self.live = bool(live)
        self.verify = bool(verify)
        # `report` states a slot violation in the record; `enforce` fails the job.
        # It is `report` today because the shipped engines predate contract 1.2
        # and mark no primary; flip it to `enforce` when they do.
        if slot_rule not in ("report", "enforce"):
            raise ValueError("slot_rule is 'report' or 'enforce'")
        self.slot_rule = slot_rule
        self.state_root = state.prepare_root(
            self._state_outside_the_package(
                self._state_outside_the_engines(state_root)))
        self.handles: list[EngineHandle] = []
        self.failures: list[EngineLinkError] = []

    @property
    def implemented_contract_version(self) -> str:
        """The contract this build implements, for a checker to compare against."""

        return contract.IMPLEMENTED_CONTRACT_VERSION

    @property
    def supported_contract_versions(self) -> tuple:
        """The contract versions this build can read."""

        return contract.SUPPORTED_CONTRACT_VERSIONS

    def below_implemented_contract(self) -> list[EngineHandle]:
        """Loaded engines that follow an older contract than this layer implements."""

        return [handle for handle in self.handles
                if handle.below_implemented_contract]

    def _state_outside_the_package(self, state_root: str) -> str:
        """Refuse a state directory inside the layer's own package, before writing.

        Writing beside the layer's own code is the same mistake as writing beside
        an engine's, with a smaller blast radius - and it happened: a run with
        its state root inside this package left a directory of engine state in a
        signed checkout, where a commit picked it up. The state root may share a
        parent with the package; it may not be inside it.
        """

        root = os.path.abspath(os.path.expanduser(str(state_root or "")))
        package = PACKAGE_ROOT
        if root == package or root.startswith(package + os.sep):
            raise EngineLinkError(
                f"refusing to keep state at {errors.shown_path(root)}: that is "
                f"inside the layer's own package at "
                f"{errors.shown_path(package)}. State belongs in the app's "
                f"directory, not beside the code",
                errors.STATE_INSIDE_PACKAGE, path=root, package=package)
        return state_root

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
                    f"refusing to keep state at {errors.shown_path(root)}: it "
                    f"overlaps the engine package at "
                    f"{errors.shown_path(package)}", errors.STATE_INSIDE_ENGINE,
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
                    source="engine", directory=directory))
                continue
            if handle.engine_id in loaded:
                # The two directories, not the id: this detail is rendered in a
                # sentence the app shows, and contract 1.4 keeps the identifier in
                # diagnostics. The id is in the fields, where a record reads it.
                other = loaded[handle.engine_id]
                self.failures.append(EngineLinkError(
                    f"two packages at {errors.shown_path(other.directory)} and "
                    f"{errors.shown_path(directory)} declare the same engine id; the "
                    f"second one is not used",
                    errors.MANIFEST_INVALID, directory=directory,
                    engine=handle.engine_id))
                continue
            # Contract 1.4: `name` is the app's label key, so two engines sharing
            # one would show the same word for different engines. The fleet is the
            # set of packages this app build loads, which is what this loop holds.
            # A package that declares no name has no key to collide with.
            if handle.info.name is not None:
                other = next((seen for seen in loaded.values()
                              if seen.info.name == handle.info.name), None)
                if other is not None:
                    self.failures.append(EngineLinkError(
                        f"two packages carry the name '{handle.info.name}': "
                        f"{errors.shown_path(other.directory)} and "
                        f"{errors.shown_path(directory)}. A name is the app's label "
                        f"key, so a collision would show one word for two engines",
                        errors.MANIFEST_INVALID, directory=directory,
                        name=handle.info.name, engine=handle.engine_id))
                    continue
            if handle.capability_error is not None:
                self.failures.append(handle.capability_error)
            loaded[handle.engine_id] = handle
        self.handles = list(loaded.values())
        return loaded

    def discovery_account(self) -> dict:
        """Every package the layer was pointed at, and where each one ended up.

        A handle list is not an account on its own: an empty list means either
        "no engine was configured" or "every engine failed to load", and those
        are different things to the person reading it. One row per configured
        directory makes the two lists add up, so a package in neither is itself
        detectable, and the reason travels with the package that is missing
        instead of becoming an absence.
        """

        def key(value: str) -> str:
            return os.path.normcase(os.path.realpath(os.path.abspath(value)))

        by_directory: dict = {}
        for failure in self.failures:
            directory = failure.fields.get("directory")
            if directory:
                by_directory.setdefault(key(str(directory)), []).append(failure)
        loaded = {key(handle.directory): handle for handle in self.handles}
        rows = []
        for directory in self.engine_dirs:
            handle = loaded.get(key(str(directory)))
            failures = by_directory.get(key(str(directory)), [])
            rows.append({
                "directory": str(directory),
                "engine": handle.engine_id if handle is not None else None,
                "loaded": handle is not None,
                "failures": [{"code": row.code, "detail": row.detail,
                              "source": row.source} for row in failures],
            })
        return {
            "configured": len(self.engine_dirs),
            "loaded": sum(1 for row in rows if row["loaded"]),
            "failed": sum(1 for row in rows if not row["loaded"]),
            # Every configured package is in one column or the other. A row that
            # is neither loaded nor refused would be a package the layer lost,
            # and `accounted` false is how that shows up instead of a short list.
            "accounted": all(row["loaded"] or row["failures"] for row in rows),
            "packages": rows,
        }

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

    def load_sentence(self, handle: EngineHandle, label: str | None = None) -> str:
        """One engine, in words. The app's label for it, never its identifier.

        Contract 1.4 makes `name` an identifier and gives the words to the app: the
        identifier belongs in diagnostics and reports, not in a sentence a person
        reads. `label` is the app's own word from its table; without one the layer
        uses the app-owned noun in `engine.label`, and the identifier is not shown.
        """

        return self.brand.say("engine.loaded",
                              label=label or self.brand.say("engine.label"),
                              version=handle.info.version)

    def failure_sentences(self) -> list[str]:
        """One sentence per engine that could not be loaded, for the app to show.

        The detail is the layer's own account of what went wrong; the product
        name is added once, by the sentence, rather than inside every detail.
        """

        sentences = []
        for exc in self.failures:
            key = ("engine.load_failed.engine" if getattr(exc, "source", "layer") == "engine"
                   else "engine.load_failed")
            # The same path the detail beside it shows, through the same shower:
            # one sentence showing a path two ways was the defect, not the fix.
            directory = exc.fields.get("directory")
            sentences.append(self.brand.say(
                key, detail=exc.detail,
                directory=(errors.shown_path(directory) if directory else "")))
        return sentences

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

        This is the app's only path to an engine: the job is built and run in a
        child process the layer owns, so the deadline and the cancellation are
        the layer's to enforce. There is no in-process branch beside it.

        The state directory is shared, so a job holds the state lock for as long
        as it runs: two jobs in one app, or two app instances, cannot write into
        it at the same time. The engine package is fingerprinted when it is
        loaded; if it changed underneath, the job is refused rather than run
        against a manifest that no longer describes the code.
        """

        self._validate(plan)
        handle = self.handle(plan.engine_id)
        if handle.fingerprint and handle.fingerprint != loader.fingerprint(handle.directory):
            raise EngineLinkError(
                f"the engine package at {errors.shown_path(handle.directory)} changed after it was "
                f"loaded", errors.ENGINE_CHANGED, directory=handle.directory)
        started = time.monotonic()
        waited = {"blocked": False}

        def announce_wait() -> None:
            """Say the job is queued, before it starts blocking on the lock.

            The stage is the layer's own word for it: `waiting`. An app that
            shows progress has to be able to tell "we are queued behind the
            previous job" from "the engine is working", because they are
            different sentences and different decisions about a timeout.
            """

            # The lock was held on the first non-blocking attempt: this job
            # blocks. Recorded as a fact, so nothing has to infer it from a
            # duration that may round to zero.
            waited["blocked"] = True
            if progress is None:
                return
            event = jobs.normalize_progress(
                {"stage": "waiting", "job_id": plan.job_id,
                 "detail": "another job is using the engine"}, plan.job_id)
            if event is not None:
                progress(event)

        mechanism: dict = {}
        with state.lock(self.state_root, on_wait=announce_wait, report=mechanism):
            lock_wait_ms = round((time.monotonic() - started) * 1000, 1)
            outcome = run_module.execute(handle, plan, self.state_root,
                                         progress=progress, cancel=cancel,
                                         timeout=timeout, slot_rule=self.slot_rule)
        outcome.lock_mechanism = mechanism or None
        outcome.lock_waited = waited["blocked"]
        outcome.lock_wait_ms = lock_wait_ms
        outcome.elapsed_ms = round((time.monotonic() - started) * 1000, 1)
        return outcome

    def _validate(self, plan: Plan) -> None:
        """A plan built by hand is a supported use, so it fails by name.

        `Plan` is exported and the README shows `link.run(plan)`, which means a
        caller can build one. The layer validates an engine's document; it has to
        validate its own input the same way instead of raising AttributeError out
        of a job build, sending the string 'None' to an engine, or running a job
        whose input does not exist.
        """

        if not isinstance(plan.inputs, Mapping) or not plan.inputs:
            raise EngineLinkError(
                "a plan must carry inputs as a mapping of kind to path, and this one "
                f"has {errors.shown_path(plan.inputs)}", errors.PLAN_INVALID)
        for kind, path in plan.inputs.items():
            if not isinstance(kind, str) or not kind.strip():
                raise EngineLinkError(
                    f"an input kind must be a non-empty string, not {kind!r}",
                    errors.PLAN_INVALID)
            if not isinstance(path, str) or not path.strip() or path.strip() == "None":
                raise EngineLinkError(
                    f"the input for {kind!r} is not a path: {errors.shown_path(path)}",
                    errors.PLAN_INVALID)
            if not os.path.isfile(path):
                raise EngineLinkError(
                    f"the input for {kind!r} does not exist: {errors.shown_path(path)}",
                    errors.PLAN_INVALID, path=path)
        if not isinstance(plan.operation, str) or not plan.operation.strip():
            raise EngineLinkError(
                f"a plan must name an operation, not {plan.operation!r}",
                errors.PLAN_INVALID)

    def cleanup(self, outcome: RunOutcome) -> bool:
        """Throw away a failed or cancelled job's working directory.

        A finished job's output belongs to the person; a job that did not finish
        leaves nothing worth keeping, and a directory per attempt is how a disk
        fills up. Returns whether anything was removed.

        It only ever removes a directory the layer created for this job — the
        outcome says so itself, and an outcome the layer did not build says
        nothing, so nothing is deleted. The previous guard was
        `_inside(workspace, dirname(workspace))`, which is true for every
        directory that exists: a check that could not fail.
        """

        import shutil

        if outcome.status == "ok" or not outcome.workspace:
            return False
        if not outcome.workspace_created:
            return False
        target = state._real(outcome.workspace)
        if target == state._real(self.state_root):
            return False
        for handle in self.handles:
            if state._inside(target, handle.state_dir):
                # The engine's own state directory is never a job workspace.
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
        """The sentence the app shows, with any contract finding in words.

        A finding never stays in a field only: whatever the status, if the
        outputs broke the contract the sentence says so, because an app that
        shows only "finished" would be showing a clean job that is not one.
        """

        sentence = self._outcome_sentence(outcome)
        # Only a job whose files are being presented as results needs the
        # finding added: a failed job's sentence already says it failed, and its
        # files are not results to judge.
        if outcome.status == "ok" and outcome.conformance and not outcome.conforming:
            extra = self.conformance_sentence(outcome)
            if extra and extra not in sentence:
                sentence = f"{sentence} {extra}"
        return sentence

    def _outcome_sentence(self, outcome: RunOutcome) -> str:
        brand = self.brand
        if outcome.status == "cancelled":
            return brand.say("job.cancelled", count=len(outcome.outputs))
        if outcome.status == "failed":
            first = outcome.errors[0] if outcome.errors else None
            code = first.code if first else "failed"
            detail = first.detail if first else ""
            if code == errors.RESULT_DOCUMENT_MISSING:
                return brand.say("job.no_result_document")
            if first is not None and first.source == "engine":
                # The engine's own words, attributed: the app's failure sentence
                # must not present them as its own finding.
                return brand.say("job.failed.engine", code=code, detail=detail)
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

    def conformance_sentence(self, outcome: RunOutcome) -> str:
        """The contract findings, in a sentence a person reads, not a field."""

        if outcome.conforming:
            return ""
        first = outcome.conformance[0].detail if outcome.conformance else ""
        return self.brand.say("job.conformance", count=len(outcome.conformance),
                              first=first)

    def conformance_sentences(self, outcome: RunOutcome) -> list[str]:
        """One sentence per finding, for an app that lists them."""

        return [self.brand.say("job.file.conformance", name=row.code, detail=row.detail)
                for row in outcome.conformance or []]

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
                # The layer's line carries the layer's own words only. An
                # engine's `readback` is free text the engine wrote, and putting
                # it inside the product's finding would make the engine's
                # sentence read as the app's check. It gets its own line,
                # attributed.
                out.append(brand.say("job.file.layer", name=name))
                if output.readback:
                    out.append(brand.say("job.file.readback", name=name,
                                         detail=output.readback))
            elif output.verification == "engine_only":
                out.append(brand.say("job.file.engine_only", name=name))
            elif output.verification == "partial":
                out.append(brand.say("job.file.partial", name=name))
            else:
                out.append(brand.say("job.file.failed", name=name,
                                     detail=output.problem or "a check did not pass"))
        return out

    def plan_sentence(self, plan: Plan, label: str | None = None) -> str:
        """Why this engine, in the app's words for it rather than its identifier.

        When the job's cost is not measured on this machine, the sentence says so
        and gives the reason - in the engine's own words when the engine gave one,
        attributed to it, because a person reading it should be able to tell the
        engine's fact from the app's guess. When the cost is current the clause does
        not appear at all: a caveat on every sentence is a caveat nobody reads.
        """

        sentence = self.brand.say("route.chosen",
                                  label=label or self.brand.say("engine.label"),
                                  reason=plan.reason)
        if plan.cost is not None and plan.cost.usable:
            return sentence
        if plan.cost_note:
            return self.brand.say("route.cost_not_measured.engine",
                                  sentence=sentence, reason=plan.cost_note)
        return self.brand.say("route.cost_not_measured.none", sentence=sentence)


__all__ = ["EngineLink", "Request", "RouteRefused", "Brand", "EngineLinkError"]
