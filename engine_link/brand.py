"""The product name and every sentence a person reads.

This is the only module in the package that holds user-facing words. The app
injects its own name and, when it wants different wording or another language,
its own table of sentences; anything it does not override falls back to the
table below. No engine carries a product name and no engine carries UI text, so
nothing an engine returns is shown to a person as it stands: an engine's own
`note` is kept as evidence in the record and the app says the same thing in its
own words.

A sentence may contain `{placeholders}`; `say()` fills them and raises
`KeyError` for a missing one rather than shipping a sentence with a hole in it.
"""

from __future__ import annotations

from typing import Mapping


# The default table. Keys are stable; the app may replace any of them.
DEFAULT_SENTENCES: dict[str, str] = {
    # -- loading -----------------------------------------------------------
    # Contract 1.4: `name` is an identifier and the app owns the words. The
    # identifier appears in records and diagnostics, never in a sentence a person
    # reads, so these two take the app's own label - supplied from its table, or
    # the app-owned noun below when it has no entry for this engine.
    "engine.label": "an engine",
    "engine.loaded": "{product} loaded {label}, version {version}.",
    "engine.load_failed": "{product} is not using the engine at {directory}: {detail}",
    "engine.load_failed.engine": (
        "{product} is not using the engine at {directory}. The engine said, in its "
        "own words: {detail}"),
    "engine.missing": "{product} found no engine package at {directory}.",
    "engine.no_manifest": (
        "The package at {directory} has no manifest and no contract surface "
        "{product} can find."),
    "engine.manifest_unreadable": (
        "The manifest at {path} could not be read: {detail}"),
    "engine.manifest_invalid": (
        "The manifest at {path} is missing {field}, so {product} cannot use the "
        "engine."),
    "engine.entry_missing": (
        "The manifest names {entry} as the way in, and the package has no such "
        "thing."),
    "engine.entry_unimportable": (
        "The engine's entry module {module} could not be imported: {detail}"),
    "engine.factory_failed": (
        "The engine could not be created: {detail}"),
    "engine.manifest_disagrees": (
        "The manifest file and the engine's own manifest disagree on {fields}; "
        "{product} uses the engine's own answer."),
    "engine.contract_version": (
        "The engine follows contract version {version} and {product} speaks "
        "{ours}, so the engine is not used."),
    "engine.duplicate": (
        "Two packages in {directory} both call themselves {id}; {product} keeps "
        "the first and ignores the second."),

    # -- state -------------------------------------------------------------
    "state.no_root": (
        "{product} needs one state directory for its engines and none was given."),
    "state.not_writable": (
        "{product} cannot write its engine state at {path}: {detail}"),
    "state.inside_engine": (
        "{product} will not keep its state at {path}: that is inside the engine "
        "package at {engine}."),
    "workspace.exists": (
        "{product} will not reuse the working directory {path}; a job always "
        "gets a new one."),

    # -- capability --------------------------------------------------------
    "capability.failed": (
        "{product} could not read what the engine can do: {detail}"),
    "capability.mismatch": (
        "The engine's capability answer says {field} is {capability} and its "
        "manifest says {manifest}, so {product} does not route to it."),
    "capability.live_failed": (
        "The live capability query failed ({detail}), so {product} uses the "
        "stored answer and every cost it does not state stays unknown."),
    "capability.live": (
        "Answered live from the engine at {at}."),
    "capability.stored": (
        "Answered from the stored measurement taken at {at}."),

    # -- costs -------------------------------------------------------------
    "cost.current": (
        "{value} {unit}, the median of {samples} successful runs (range {low} to "
        "{high})."),
    "cost.current.short": "{value} {unit}",
    "cost.unknown": "cost unknown",
    "cost.unknown.expired": (
        "cost unknown: the last measurement expired on {date}"),
    "cost.unknown.undersampled": (
        "cost unknown: {samples} of the {needed} successful runs it needs"),
    "cost.unknown.none": "cost unknown: no successful run has measured it yet",
    # A row the engine measured on another build is not a row nobody measured. The
    # numbers exist and do not describe this build, and a person who reads "no run has
    # measured it" will wait for a measurement that will never come.
    "cost.unknown.elsewhere": "cost unknown: the numbers in the table were measured "
                              "on another build and do not apply here",
    "cost.unknown.engine": (
        "cost unknown: the engine itself reports it as unknown"),
    "cost.unknown.not_estimable": (
        "cost unknown for this request: it is measured per {per}, and the "
        "request does not state a {per}"),
    "cost.estimated": "about {value} ms for this job ({basis})",

    # -- routing -----------------------------------------------------------
    "route.chosen": "{product} chose {label}: {reason}.",
    "route.reason.only_engine": (
        "it is the only engine that declares {operation} for {kind} input"),
    "route.reason.cheapest": (
        "it has the lowest current measured cost, {estimate}"),
    "route.reason.capability": (
        "no engine has a current measured cost for this job, so the choice is "
        "by declared capability"),
    "route.reason.asked": "the request names this engine",
    "route.cost_not_measured.engine": (
        "{sentence} How long it takes is not measured on this machine; the engine "
        "reports: {reason}"),
    "route.cost_not_measured.none": (
        "{sentence} How long it takes is not measured on this machine: no successful "
        "run has measured it yet."),
    "route.rejected.costlier": "costlier: {estimate}",
    "route.rejected.no_cost": (
        "no current measured cost, so it cannot be compared on cost"),
    "route.rejected.no_cost_detail": (
        "no current measured cost ({detail}), so it cannot be compared on cost"),
    "route.rejected.cannot": "cannot do this job: {reason}",
    "route.refused": "{product} cannot do this job: {reason}.",
    "route.refused.no_engine": (
        "no engine declares {operation} for {kind} input"),
    "route.refused.unavailable": (
        "the {id} engine declares {operation} but reports it unavailable: {reason}"),
    "route.refused.input_format": (
        "the {id} engine does not accept {format} files for {operation}"),
    "route.refused.language": (
        "the {id} engine does not offer {language} for {operation}"),
    "route.refused.engine_down": (
        "the {id} engine cannot be used: {reason}"),

    # -- options -----------------------------------------------------------
    "option.chosen": "{dimension}: {value} ({reason}).",
    "option.reason.asked": "you asked for this",
    "option.reason.cheapest": "lowest current measured cost",
    "option.reason.default": "the engine's declared default",
    "option.reason.only": "the only value that works for this request",
    "option.reason.unmeasured": "offered, but no successful run has measured it",
    "option.reason.elsewhere": "offered, but the numbers in the table were measured "
                              "on another build and do not apply here",
    "option.reason.engine_note": "the engine reports: {reason}",
    "option.reason.not_default": (
        "offered, but the engine's declared default was chosen"),
    "option.reason.unproven": (
        "offered, but quality in {language} has not been measured"),
    "option.reason.misses": "cheaper, but {caveat}",
    "option.reason.not_cheaper": (
        "offered, and not cheaper than the default on this machine"),
    "option.provider.needs_key": (
        "every provider here needs your own key, so none is chosen for you; name "
        "the one you set up"),
    "option.reason.voice_unmeasured": (
        "offered; per-voice quality is not measured"),
    "option.reason.costlier_same_result": (
        "the same result at a higher measured cost"),
    "option.frame_region.full": (
        "reads every frame whole, so nothing outside a subtitle band is missed"),
    "option.frame_region.subtitle_band": (
        "reads only the bottom quarter of each frame, so text above it is missed"),
    "option.language.auto": "detect the language automatically",
    "option.language.named": "read as {language}",
    "option.language.quality": (
        "measured on the test corpus: median {value} {unit} over {samples} scored reads"),
    "option.voice.default": (
        "the first voice the engine lists for {language}; per-voice quality is "
        "not measured"),
    "option.voice.engine_picks": (
        "the engine picks the voice for {language} itself, preferring its main "
        "region's voice; every voice it lists is offered in the choices"),
    "option.workers.two": (
        "two workers read the same frames in the same order and give the same "
        "result; {cost}"),
    "option.workers.one": (
        "one worker: no successful run has measured a two-worker cost for this job"),
    # The same two facts as the cost sentences: a two-worker row measured on another build
    # is not a row nobody measured, and saying so sends someone to wait for a run that has
    # already happened elsewhere.
    "option.workers.one_elsewhere": (
        "one worker: the two-worker numbers in the table were measured on another build "
        "and do not apply here"),
    "option.workers.one_expired": (
        "one worker: the two-worker measurement expired on {date}"),
    "option.workers.one_undersampled": (
        "one worker: the two-worker cost has {samples} of the {needed} runs it needs"),
    "option.workers.one_engine": (
        "one worker: the engine says its two-worker cost is not current"),
    "option.workers.one_cores": (
        "one worker: this machine reports fewer than two cores"),
    "option.intent.engine": (
        "the engine works the intent out from the target format"),
    "option.engine_wording": "(the engine's wording: {text})",

    # -- jobs --------------------------------------------------------------
    "job.started": "{product} started {operation} on the {id} engine ({job_id}).",
    "job.progress": "{stage}: {done} of {total}",
    "job.ok": (
        "Finished. {count} output(s), each one read back by the engine and "
        "verified."),
    "job.ok.counts": (
        "Finished. {total} file(s): {checked} checked by {product} itself and "
        "{engine_only} read back by the engine only."),
    "job.file.layer": "{name}: checked by {product} itself",
    "job.file.readback": (
        "{name}: the engine read it back and said, in its own words: {detail}"),
    "job.file.engine_only": (
        "{name}: the engine read it back; {product} did not check what is inside"),
    "job.file.partial": "{name}: partial, the job did not finish",
    "job.file.failed": "{name}: failed ({detail})",
    "job.ok.no_output": "Finished. The engine produced its result document.",
    "job.conformance": (
        "The engine's outputs do not meet the contract: {count} finding(s). {first}"),
    "job.file.conformance": "{name}: {detail}",
    "job.unverified": (
        "Finished, but {count} output(s) did not verify: {detail}"),
    "job.failed": "The job failed: {code}. {detail}",
    "job.failed.engine": (
        "The job failed: {code}. The engine said, in its own words: {detail}"),
    "job.cancelled": (
        "The job was cancelled. {count} partial output(s) are on disk and none "
        "of them counts as a result."),
    "job.no_result_document": (
        "The engine reported success but its result document is missing, so the "
        "job counts as failed."),
    "job.output_missing": (
        "The engine listed {path} as an output and there is no such file."),
    "job.size_mismatch": (
        "The engine reported {claimed} bytes for {path} and the file is {actual} "
        "bytes, so it is not treated as verified."),
    "job.raised": (
        "The engine raised {type} instead of returning a result: {detail}"),
    "job.invalid_result": (
        "The engine returned something that is not a result document: {detail}"),
    "job.empty": (
        "The engine reported success and returned neither an output nor a result "
        "document."),
    "job.status": "status {status}",

    # -- verification ------------------------------------------------------
    "verified.yes": "verified: {readback}",
    "verified.no": "not verified",
    "verified.engine_said": "the engine said verified: {readback}",
}


class Brand:
    """The product's name and its sentences, injected by the app.

    `product` is the one place the name exists: nothing else in the package
    writes it. `sentences` overrides any key in the default table, so the app
    can localise or reword without touching the layer.
    """

    def __init__(self, product: str, sentences: Mapping[str, str] | None = None):
        name = (product or "").strip()
        if not name:
            raise ValueError("the product name must be given: the engines carry none")
        self.product = name
        self._sentences = dict(DEFAULT_SENTENCES)
        if sentences:
            self._sentences.update({str(k): str(v) for k, v in sentences.items()})

    # -- the table ---------------------------------------------------------
    def keys(self):
        return sorted(self._sentences)

    def has(self, key: str) -> bool:
        return key in self._sentences

    def template(self, key: str) -> str:
        try:
            return self._sentences[key]
        except KeyError as exc:  # a missing key is a programming error, not a state
            raise KeyError(f"no sentence for {key!r}") from exc

    def say(self, key: str, **values) -> str:
        """One sentence, filled. A missing placeholder raises rather than ships."""
        template = self.template(key)
        values.setdefault("product", self.product)
        try:
            return template.format(**values)
        except KeyError as exc:
            raise KeyError(
                f"the sentence {key!r} needs {exc.args[0]!r} and it was not given"
            ) from exc

    def maybe(self, key: str, fallback: str = "", **values) -> str:
        """A sentence when the table has it, otherwise the caller's fallback."""
        if key not in self._sentences:
            return fallback
        return self.say(key, **values)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Brand({self.product!r}, {len(self._sentences)} sentences)"
