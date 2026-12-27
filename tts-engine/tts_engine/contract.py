"""The shared engine contract for the TTS engine.

Four things and nothing else: a manifest, a capability query, one run call, and
state under the engine's own key. Every number carries its basis and the date it
was measured; a field that does not apply is present and empty.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import os
import re
import shutil
import tempfile
import time

from .dub import MAX_TRACK_MS
from typing import Dict, List, Optional

from . import audio
from .subtitles import SubtitleFormatError
from .dub import (VERSION, MAX_CUES, MAX_INPUT_BYTES, PROGRESS_STAGES, DubOptions,
                  NoSpeakableText, NoUsableAudio, OutputBusy, RunCancelled,
                  STAGE_DONE, STAGE_MUXING, STAGE_STARTING, STAGE_VERIFYING,
                  VideoTooShort, dub_targets)
from .providers import get_provider
from .providers.base import ProviderError
from .mux import mux_dub
from .state import StateStore
from .sync import SyncOptions
from .targets import Target, VoiceLanguageError
from . import subtitles as subtitles_mod
from .verify import fingerprints_match, readback, track_fingerprint, verify_dir

CONTRACT_VERSION = "1.4"
ENGINE_NAME = "tts"          # an identifier, not a label: the app owns the words


def build_identity(root: str = None) -> str:
    """`<version>+<12 hex>` over the files this package ships.

    A release label is not an identity: this engine was 0.4.0 in r10 and in r15, so a
    consumer holding `version` alone cannot tell two packages apart. The hash is over
    one line per shipped file, `<sha256>  <path>`, sorted by POSIX path, so a file
    moved from one path to another changes the build even when nothing inside it did.
    The manifest is excluded because it carries this value, and caches are excluded
    because they are not shipped. No timestamps, no absolute paths, no counters: the
    same tree packs to the same build.
    """
    import hashlib

    digest = hashlib.sha256(identity_text(root).encode("utf-8")).hexdigest()
    return f"{VERSION}+{digest[:12]}"


MACHINE_IDENTITY_TOOLS = ("ffmpeg", "ffprobe")

_MACHINE_IDENTITY_CACHE = {}


def _file_sha256(path: str) -> str:
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def machine_identity() -> dict:
    """The identity of the machine that renders a number: the bytes it runs.

    A build value cannot answer this. It is a digest over the files the package ships, so
    it travels inside the package and says the same thing on every machine that unpacks
    it - what was shipped, never who measured. A version string cannot answer it either:
    two builds of ffmpeg 6.0 can return different durations for the same audio, and the
    number that matters is which bytes ran.

    So the identity is the content digest of every external binary this engine runs, over
    one line per binary, `<name> <sha256>`, sorted by name. ffmpeg is the minimum and
    ffprobe is beside it because the duration and the track checks both come from them.
    A Python-level detail belongs here only if it changes a measured number, and then as
    the digest of that thing rather than the interpreter's version.

    When no binary can be located there is no identity, and the answer says so instead of
    inventing one: `current` is false and `reason` names what could not be found. A row
    measured on a machine that cannot be named is published as not current - a guess in
    this field is exactly the defect the stamp exists to catch.

    The located path is deliberately not published: a machine path is true on one machine
    and false everywhere the manifest is read.
    """
    import hashlib
    from tts_engine import audio

    binaries = []
    for name in MACHINE_IDENTITY_TOOLS:
        path = audio.resolve_tool(name)
        if not path:
            binaries.append({"name": name, "sha256": None,
                             "reason": "not found on this machine"})
            continue
        try:
            stat = os.stat(path)
            key = (path, stat.st_size, stat.st_mtime_ns)
            digest = _MACHINE_IDENTITY_CACHE.get(key)
            if digest is None:
                digest = _file_sha256(path)
                _MACHINE_IDENTITY_CACHE.clear()
                _MACHINE_IDENTITY_CACHE[key] = digest
        except OSError as exc:
            binaries.append({"name": name, "sha256": None,
                             "reason": f"could not be read: {exc.strerror}"})
            continue
        binaries.append({"name": name, "sha256": digest})
    known = [b for b in binaries if b["sha256"]]
    if not known:
        return {"identity": None, "current": False, "binaries": binaries,
                "reason": "no binary this engine runs could be located, so the machine "
                          "that produced a number cannot be named; rows it rendered are "
                          "published as not current rather than stamped with a guess"}
    text = "".join(f"{b['name']} {b['sha256']}\n" for b in known)
    # No prose field here: this block is a record, and the manifest carries sentences only in
    # the fields the contract exempts. How the identity is built is written in ENGINE-NOTES.
    return {"identity": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
            "current": True, "binaries": binaries}


def identity_text(root: str = None, paths=None) -> str:
    """The text a build value is a digest of: one `<sha256>  <path>` line per file.

    Sorted by POSIX path, and every line ends with a single `\n` including the
    last. Sorting the rendered line would sort by digest, which is a different
    order and a different digest for the same tree; a consumer recomputing this
    from a package has to land on the same text as the package, so the rule is
    written here once and the test below pins it to a vector.
    """
    import hashlib

    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    lines = []
    for rel in sorted(paths if paths is not None else shipped_paths(root)):
        with open(os.path.join(root, rel), "rb") as fh:
            lines.append(f"{hashlib.sha256(fh.read()).hexdigest()}  {rel}\n")
    return "".join(lines)


NOT_SHIPPED_DIRS = {"__pycache__", ".pytest_cache", ".git", "out"}


def shipped_paths(root: str = None) -> list:
    """The files this package ships, read from the declaration in `shipped`.

    Declared, not discovered. A walk answers "what is in this directory now", which
    is a different set the moment anything writes a file beside the package, and a
    build value that names the directory rather than the package stops matching the
    package while the package is unchanged. The declaration is the source; the
    manifest publishes it and the build is a digest over it.
    """
    from .shipped import SHIPPED_PATHS

    return list(SHIPPED_PATHS)
# The per-format audio tolerance and the run's aggregate tolerance are two different
# checks, and the sentence below quotes both because a reader who sees only one will
# predict the wrong outcome: the per-output comparison is 1 ms for a wav and 48 ms for an
# mp3, while 250 ms is the aggregate length error the run compares. The numbers live here
# so the sentence and the audio_length_tolerance entries cannot drift apart, and a test
# checks them against verify.THRESHOLDS as well.
AUDIO_LENGTH_TOLERANCE_MS = {"wav": 1, "mp3": 48}
AGGREGATE_DURATION_ERROR_MS = 250

VERIFICATION_RULE = (
    "each output was read back from disk and compared with what this run wrote: audio "
    "decoded and its length compared with the report within the format's tolerance in "
    "audio_length_tolerance - %d ms for a wav, %d ms for an mp3 - and the run's aggregate "
    "length error compared within %d ms; subtitles parsed and their timeline checked "
    "against the cue count the report claims, the JSON report parsed with its required keys "
    "present, the rendered report read and non-empty, the video decoded and its length "
    "compared with the dub within 1000 ms. outputs[].checks names which of those held for "
    "that file, and outputs[].verified is true only when they all did."
    % (AUDIO_LENGTH_TOLERANCE_MS["wav"], AUDIO_LENGTH_TOLERANCE_MS["mp3"],
       AGGREGATE_DURATION_ERROR_MS))

DOES_NOT_ESTABLISH = [
    "that the audio matches the text it was given, or that any word was spoken correctly",
    "that a provider's voice stayed the same across a run, or is the voice the caller asked for",
    "that a number in the report was measured rather than derived: the basis field says which",
    "that the picture was not edited: a padded video says so in the result's warnings",
    "that the timing is right for a listener: placement is measured in the report, not judged",
    "that any file outside the outputs directory is intact, or that the state store was written",
    "that a language the catalogue covers was pronounced as a native speaker would say it",
]

# The engine's own rule for a cancel, used only when no measurement is shipped.
# Contract 1.2: the one primary format per kind. Another format of the same kind
# in the same language is an alternate of it, never a second answer.
PRIMARY_FORMAT = {"audio": None, "subtitles": "srt", "structured": "json",
                  "text": "md", "video": "mp4"}
# The report key that carries each kind's primary file, so an alternate can name
# the primary's path rather than its format (contract 1.3).
PRIMARY_KEY = {"subtitles": "srt", "structured": "report_json", "text": "report_md"}
# The delivered track is a WAV, which is sample-exact: the source check needs
# rounding slack, not an encoder's frame.
AUDIO_TOLERANCE_MS = 5
CANCEL_POLL_MS = 50
CANCEL_UNWIND_MS = 150


def contract_version_pair(value=CONTRACT_VERSION):
    """R2: compare the contract version as two integers, never as text."""
    major, _, minor = str(value).partition(".")
    return int(major or 0), int(minor or 0)
EXPIRY_RULE = "90 days or an engine version change, whichever comes first"
ENVELOPE_DAYS = 90
COST_SAMPLE_LIMIT = 5
COST_MIN_SAMPLES = 3
TOLERANCE_FRACTION = 0.5
ID = "tts"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST_PATH = os.path.join(HERE, "manifest.json")
MEASUREMENTS_PATH = os.path.join(HERE, "measurements.json")

INPUT_KINDS = ("subtitles", "subtitle", "srt", "vtt")
"""The input kinds this engine reads. Contract v1.1: one list of {kind, path}."""


PROVEN_LANGUAGES = [
    ("ar", "Arabic"), ("en", "English"), ("fr", "French"), ("de", "German"),
    ("tr", "Turkish"), ("ko", "Korean"), ("ja", "Japanese"), ("es", "Spanish"),
    ("zh-Hans", "Chinese (Simplified)"),
]

# fields every engine carries but TTS does not use, each with a reason
# what the engine does not handle at all, each with a reason; a list, not a map,
# because these fields do not exist in any document of ours
SCOPE_EXCLUDED = [
    {"field": "pages",
     "reason": "TTS reads subtitle files (srt, vtt); it has no concept of a page"},
    {"field": "images",
     "reason": "TTS reads text; given an image it fails with 'no cues parsed'"},
    {"field": "tables",
     "reason": "TTS reads subtitle cues; it does not extract tables from anything"},
    {"field": "spreadsheets",
     "reason": "TTS reads subtitle files only; a spreadsheet fails with 'no cues parsed'"},
    {"field": "documents",
     "reason": "TTS reads subtitle files only, not document formats: a docx fails "
               "with 'no cues parsed'"},
]

# The codes `languages[].note` and `languages_note` may carry. Declared here rather than
# written as bare strings where they are emitted, so the prose check has an enumeration to
# compare the shipped documents against in both directions: a code the engine emits and no
# document lists is a code the app cannot branch on, and a document listing a code the engine
# no longer emits is a claim about behaviour that is not there.
NOTE_CODES = (
    "catalogue-probed",   # this run probed the service; `voices` says what it returned
    "catalogue-cached",   # a catalogue was read from the state store; this run did not probe
    "no-catalogue-yet",   # no catalogue has been fetched at all, so the voices are null
)

# The names `outputs[].checks` may carry. Two are families with the tolerance in the name:
# `duration_matches_report_within_<tol>ms` and `starts_match_subtitle_within_<ms>ms`. The
# verification rule tells a caller to branch on these, so they are declared beside the note
# codes and compared with the documents the same way.
CHECK_NAMES = (
    "decoded", "samples_present", "duration_matches_report_within_<tol>ms", "audible",
    "parsed", "timeline_ok", "cue_count_matches_report", "cue_count_matches_subtitle",
    "timings_in_order", "starts_match_subtitle_within_<ms>ms",
    "word_timings_inside_their_cue", "read", "non_empty", "present", "json_parsed",
    "required_keys_present", "text_matches_report", "track_reaches_last_cue",
    "audio_track_matches_dub",
)

# The one code `cancellation.granularity` carries: a cancel lands mid-unit. It is polled
# every 50 ms while a provider request is in flight and every 100 ms while an external tool
# runs, and it interrupts the work in flight rather than waiting for the next boundary - a
# cancelled run publishes nothing partial. The earlier wording ("never inside one") was
# contradicted by the watcher in dub.py and by a shipped measurement of a cancel returning
# while a provider request was in flight.
CANCELLATION_GRANULARITIES = ("mid_unit",)

# fields that exist in the document and are null there, each with the reason
NOT_APPLICABLE = {
    "languages[].voices": "no-catalogue-yet",
    # `voice_catalogue` answers "what did the provider's catalogue say" and is null
    # until it has been probed. `languages_note` was listed here too and removed in
    # r37: it always carries one of NOTE_CODES and is
    # never null, so not_applicable() never emitted the entry. A dictionary entry
    # nothing produces is a claim the code does not make.
    "voice_catalogue": "no-catalogue-yet",
}


CODEC_ENTRIES = {
    "accepts[].codecs.video": "cli-step",
    "accepts[].codecs.audio": "output-only",
    "accepts[].codecs.subtitle": "text-file",
}


COST_CODEC_ENTRIES = {
    "costs[].codecs.video": "no-video",
    "costs[].codecs.subtitle": "text-file",
}


ERROR_CODES = (
    "bad_encoding", "bad_timestamp", "binary_missing", "cancelled", "catalogue_unavailable",
    "input_missing", "inputs_malformed", "job_malformed", "measure_failed", "mux",
    "no_language",
    "no_speakable_text", "no_usable_audio", "options_malformed", "output_busy",
    "output_slot_duplicate", "provider_failed", "provider_unavailable", "readback",
    "run_failed", "state_lock_timeout", "state_path", "text_language_uncovered",
    "track_shorter_than_source",
    "unsupported_operation", "verify", "video_audio_mismatch", "video_shorter_than_dub",
    "video_too_short", "video_unreadable", "voice_language_mismatch",
)

# The codes a run result carries in `errors[]` and `warnings[]`. One namespace, not two: a
# state store that cannot be written does not fail a delivery that is already complete, so
# the same code can arrive as a warning where another path would make it an error.
WARNING_CODES = ("state_lock_timeout", "state_unreadable", "state_write")

RUN_CODES = tuple(sorted(set(ERROR_CODES) | set(WARNING_CODES)))

# The codes the cache answer carries: when the file is safe to delete, and what rebuilds it.
CACHE_CODES = ("any-time", "next-live-query")

# The codes `resources.external_binaries[].install` carries: how to install the binary.
BINARY_INSTALL_CODES = ("apt-or-brew", "with-ffmpeg")

# One registry, so a vocabulary added anywhere is either in here or visibly absent from it.
# A union typed once by hand is how the prose check came to cover four vocabularies while
# three more - progress stages, output checks, cancellation granularity - went unchecked.
CODE_VOCABULARIES = {
    "note": NOTE_CODES,
    "not_applicable": tuple(sorted(set(NOT_APPLICABLE.values()))),
    "codec": tuple(sorted(set(CODEC_ENTRIES.values()))),
    "cost_codec": tuple(sorted(set(COST_CODEC_ENTRIES.values()))),
    "progress": PROGRESS_STAGES,
    "check": CHECK_NAMES,
    "cancellation_granularity": CANCELLATION_GRANULARITIES,
    "run": RUN_CODES,
    "cache": CACHE_CODES,
    "binary_install": BINARY_INSTALL_CODES,
}


def not_applicable(null_language_voices: bool = False, codecs: bool = False,
                   cost_codecs: bool = False, catalogue_absent: bool = False) -> dict:
    """Only the fields that are actually null in the document being built."""
    entries = {}
    if null_language_voices:
        entries["languages[].voices"] = NOT_APPLICABLE["languages[].voices"]
    if catalogue_absent:
        entries["voice_catalogue"] = NOT_APPLICABLE["voice_catalogue"]
    if codecs:
        entries.update(CODEC_ENTRIES)
    if cost_codecs:
        entries.update(COST_CODEC_ENTRIES)
    return entries

LICENCE = {"provider": "edge", "licence": "Microsoft service terms",
           "commercial": False,
           "note": "development use; swap the provider before shipping"}

ENGINE_LICENCE = {
    "id": "proprietary",
    "path": "LICENSE",
    "copyright": "Copyright (c) 2026 Aasem Emam. All rights reserved.",
    "dependencies_file": "THIRD_PARTY.md",
    "note": "proprietary, all rights reserved; third-party components keep their own "
            "licences, listed in THIRD_PARTY.md",
}

EXTERNAL_BINARIES = [
    {"name": "ffmpeg", "min_version": "6.0",
     "install": "apt-or-brew"},
    {"name": "ffprobe", "min_version": "6.0",
     "install": "with-ffmpeg"},
]


def _version_tuple(text: str):
    """The first two numbers in a version string, as a tuple, for comparison."""
    parts = re.findall(r"\d+", str(text) or "")
    return tuple(int(p) for p in parts[:2]) or (0,)


def _today() -> str:
    return _dt.date.today().isoformat()


PINNED_DATE = "2026-12-26"


_MEASUREMENTS = None


def _measurements() -> dict:
    """The measurements file the manifest is built on, loaded once."""
    global _MEASUREMENTS
    if _MEASUREMENTS is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "measurements.json")
        try:
            with open(path, encoding="utf-8") as fh:
                _MEASUREMENTS = json.load(fh)
        except (OSError, ValueError):
            _MEASUREMENTS = {}
    return _MEASUREMENTS


def _recorded_at(ref: Optional[str]) -> Optional[str]:
    """The date the artefact a `sample_ref` names records for itself.

    An envelope that says `basis: measured` and carries `measured_at` must be dated by the
    measurement, not by the build. Those were the same day for every earlier cut by luck;
    the first build that crossed a day boundary shipped 88 envelopes dated a day after the
    artefact they cite, and a re-build moved the date without re-measuring - which also
    silently renewed the 90-day expiry the audit promises.
    """
    if not ref or not isinstance(ref, str):
        return None
    prefix = "file:measurements.json#artefacts."
    if not ref.startswith(prefix):
        return None
    entry = (_measurements().get("artefacts") or {}).get(ref[len(prefix):]) or {}
    recorded = entry.get("recorded_at")
    return str(recorded)[:10] if recorded else None


def _manifest_date() -> str:
    """The date the manifest's envelopes carry when nothing better is known.

    The manifest ships inside the package, so a date read from the clock made every policy
    envelope - and every `expires_at` derived from one - a function of the day the file was
    built, and the gate's comparison of the served manifest with a regenerated one passed
    only on the build day. The date comes from the measurements the manifest is built on.
    A measured envelope does not use this at all: it is dated by the artefact it cites,
    through `_recorded_at`.
    """
    measurements = _measurements()
    # The anchor is the newest measurement, not a constant: it moves exactly when something
    # was measured, which is the only event that justifies renewing an expiry, and a rebuild
    # moves nothing. PINNED_DATE survives only as the last resort for an unreadable file.
    dates = [str(artefact.get("recorded_at"))[:10]
             for artefact in (measurements.get("artefacts") or {}).values()
             if artefact.get("recorded_at")]
    if dates:
        return max(dates)
    return str(measurements.get("measured_on") or PINNED_DATE)[:10]


def disk_basis() -> dict:
    """What a dub costs on disk, as a basis with a stated tolerance.

    One name per number: `published_mb_per_minute` covers the files a run leaves in place (wav, mp3,
    the retimed subtitle, the word timings and the two report renderings) and
    does not depend on cue count. `clips_kb_per_cue` is the per-cue audio, which
    does, and so does its length: the clip cost is published first per second of
    speech, `clips_kb_per_second`, which carries no cue-length assumption at all,
    and only then per cue, whose entry names the cue length it assumes.
    `with_clips_mb_per_minute` combines them at the cue density the measurement
    used, and says so, so a reader knows which assumption is theirs to change.
    """
    record = read_measurements()
    art = (record.get("artefacts") or {}).get("disk-basis") or {}
    values = art.get("values") or {}
    at = art.get("recorded_at")
    published = values.get("published_mb_per_minute")
    per_cue = values.get("clip_kb_per_cue")
    tolerance = values.get("tolerance_fraction") or 0.15
    density = values.get("cues_per_minute")
    if published is None or per_cue is None:
        return {
            "published_mb_per_minute": policy(
                4.1, "MB/min",
                "no disk measurement is shipped with this build, so this is the figure "
                "measured on 26 December 2026: published files only, mp3 192k, flat from 10 "
                "to 40 minutes"),
            "clips_kb_per_cue": policy(
                300, "KB/cue",
                "no disk measurement is shipped with this build; clip size follows the "
                "spoken text of each cue"),
            "measured": False,
        }
    ref = "file:measurements.json#artefacts.disk-basis"
    with_clips = round(published + per_cue * density / 1000.0, 2) if density else None
    clip_seconds_per_cue = values.get("clip_seconds_per_cue") or 0.0
    # what the clip figure counts, so a reader can reproduce or dispute it: the
    # format, the bit depth and how many files a cue leaves behind
    clip_format = values.get("clip_format") or "wav, 24 kHz mono"
    clip_per_second = values.get("clip_kb_per_second") or (
        round(per_cue / clip_seconds_per_cue, 1) if clip_seconds_per_cue else per_cue)
    published_envelope = dict(
        measured(published, "MB/min",
                 "published files only (wav, mp3, srt, words.vtt, two reports), mp3 "
                 "192k, clips dropped, flat from 10 to 40 minutes", at=at, ref=ref),
        tolerance=round(published * tolerance, 2),
        **clips_condition(clips="dropped", per="minute",
                          cue_count_dependent=False))
    return {
        # The single figure, for a reader or a gate that asks for one: it is the
        # published-files number, which does not depend on cue count. The clip cost
        # is a second figure, because one number cannot carry both.
        # one number, one name. `disk_mb_per_minute` used to sit here as an alias
        # of this same figure, and a reader could not tell an alias from a second
        # measurement that happened to agree.
        "published_mb_per_minute": dict(published_envelope),
        "clips_kb_per_second": dict(
            measured(clip_per_second, "KB/s",
                     f"the per-cue clips as this engine's offline provider writes them "
                     f"({clip_format}), divided by the speech those cues carried",
                     at=at, ref=ref),
            tolerance=round(clip_per_second * tolerance, 1),
            **clips_condition(clips="kept", codec="wav", sample_rate_hz=24000, channels=1,
                              per="second-of-speech")),
        "clips_kb_per_second_mp3": dict(
            derived(24.0, "KB/s",
                    ["192 kbit/s is 24 KB per second of clip, and an mp3 clip covers exactly the "
                     "speech it carries"]),
            tolerance=round(24.0 * tolerance, 1),
            **clips_condition(clips="kept", codec="mp3", bitrate_kbps=192,
                              per="second-of-speech")),
        "clips_kb_per_cue": dict(
            measured(per_cue, "KB/cue",
                     f"the per-cue clips as this engine's offline provider writes them "
                     f"({clip_format}), which follow the spoken text of each cue; this is "
                     f"the per-second figure times the {clip_seconds_per_cue:.2f} s of speech "
                     f"per cue this build measured, so the cue length is part of the number",
                     at=at, ref=ref),
            tolerance=round(per_cue * tolerance, 1),
            **clips_condition(clips="kept", codec="wav", sample_rate_hz=24000, channels=1,
                              per="cue",
                              assumes_speech_seconds_per_cue=clip_seconds_per_cue,
                              see="clips_kb_per_second")),
        # The same clip cost without the cue-length assumption: KB per second of
        # speech. A per-cue figure means nothing until someone states how long a
        # cue is, so the number that carries no assumption is published beside it.
        "clips_kb_per_cue_mp3": dict(
            derived(round(clip_seconds_per_cue * 24.0, 1), "KB/cue",
                    [f"192 kbit/s is 24 KB per second of clip, times the "
                     f"{clip_seconds_per_cue:.2f} s of speech per cue this build measured, "
                     f"so the cue length is part of the number"]),
            tolerance=round(clip_seconds_per_cue * 24.0 * tolerance, 1),
            **clips_condition(clips="kept", codec="mp3", bitrate_kbps=192, per="cue",
                              assumes_speech_seconds_per_cue=clip_seconds_per_cue,
                              see="clips_kb_per_second_mp3")),
        "with_clips_mb_per_minute": dict(
            derived(with_clips, "MB/min",
                    [f"{published} MB/min published + {per_cue} KB per cue x {density} cues "
                     f"per minute (the density this measurement used, not a promise about "
                     f"yours)"]),
            tolerance=round((with_clips or 0) * tolerance, 2),
            **clips_condition(clips="kept", per="minute", cues_per_minute=density)),
        "measured": True,
    }


def cache_answer() -> dict:
    """Where the engine keeps disposable data, and what happens if it goes.

    The voice catalogue is a cache: the next live query rebuilds it. It lives
    under the app's state root, in a directory named for what it holds, and never
    inside the engine's own package, because an engine that writes into its own
    install changes the code underneath a running app (and fails outright on a
    read-only install).
    """
    return {
        "kind": "disposable",
        "path": "state/voice-cache/edge_voices.json",
        "inside_package": False,
        "safe_to_delete": "any-time",
        "rebuilt_by": "next-live-query",
    }


def cancellation_answer() -> dict:
    """How fast a cancel takes effect, with the two cases named separately.

    One number cannot describe both. A cancel that lands while a provider
    request is in flight is noticed within one poll and interrupts the request;
    a cancel that lands while an external tool is running kills the child
    process. Each case is measured by `tools/measure_cancel.py` and shipped in
    `measurements.json` under the `cancel-bounds` artefact, so a reader can
    reproduce both. `worst_case_ms` is the slower of the two, because that is
    the number an app has to plan for.
    """
    record = read_measurements()
    art = (record.get("artefacts") or {}).get("cancel-bounds") or {}
    values = art.get("values") or {}
    synthesis = values.get("synthesis_ms")
    step = values.get("step_ms")
    at = art.get("recorded_at")
    if synthesis is None or step is None:
        return {
            "granularity": "mid_unit",
            "worst_case_ms": policy(
                CANCEL_POLL_MS + CANCEL_UNWIND_MS, "ms",
                "no cancel measurement is shipped with this build, so the number is the "
                "engine's own rule: one poll (50 ms) to notice the cancel, plus the time to "
                "kill the work in flight and unwind it"),
            "measured": False,
            "note": "run tools/measure_cancel.py to measure both cases and ship them",
        }
    ref = "file:measurements.json#artefacts.cancel-bounds"
    trials = values.get("trials")
    detection = values.get("detection_bound_ms") or 100
    worst = round(detection + max(synthesis, step), 1)
    return {
        "granularity": "mid_unit",
        # Two promises, and they differ: how long until a cancel is noticed at all
        # (a poll interval, a rule), and how long the work then takes to unwind
        # (measured). Publishing only the measured part understates the wait.
        "detection_bound_ms": policy(
            detection, "ms",
            "a cancel is polled every 50 ms while a provider request is in flight and every "
            "100 ms while an external tool runs, so it is noticed within 100 ms"),
        "measured_return_ms": measured(
            max(synthesis, step), "ms",
            f"slowest of {trials} trials per case, measured from the cancel being visible to "
            f"the run returning; this is the maximum of the two case figures below "
            f"(in_flight_request_ms and external_tool_step_ms), so when the external tool is "
            f"the slower case this number and external_tool_step_ms are one measurement, not "
            f"two that happen to agree", at=at, ref=ref, values=[synthesis, step]),
        "worst_case_ms": derived(
            worst, "ms",
            [f"{detection} ms detection bound + {max(synthesis, step)} ms measured return"]),
        "in_flight_request_ms": measured(
            synthesis, "ms",
            f"cancel to return while a provider request is in flight, {trials} trials",
            at=at, ref=ref),
        "external_tool_step_ms": measured(
            step, "ms",
            f"cancel to return while ffmpeg is encoding, {trials} trials", at=at, ref=ref),
        "how": "polled-50ms",
        "measured": True,
    }


def clips_condition(clips: str, per: str, codec: str = None,
                    sample_rate_hz: int = None, channels: int = None,
                    bitrate_kbps: int = None, cues_per_minute: int = None,
                    assumes_speech_seconds_per_cue: float = None,
                    cue_count_dependent: bool = None, see: str = None) -> dict:
    """How a disk figure was obtained, as fields rather than as a sentence.

    Contract 1.4 closes the free-text list, and "clips kept, wav, 24 kHz mono; per second
    of speech" was four facts and a basis wearing a sentence. Split, a reader can still
    reconstruct the number: which clips were counted, in what container at what rate and
    channel count, over what unit, and what it assumed about cue length. A field that does
    not apply is omitted rather than nulled, so the record stays a record.
    """
    parts = {"clips": clips, "per": per}
    for key, value in (("codec", codec), ("sample_rate_hz", sample_rate_hz),
                       ("channels", channels), ("bitrate_kbps", bitrate_kbps),
                       ("cues_per_minute", cues_per_minute),
                       ("assumes_speech_seconds_per_cue", assumes_speech_seconds_per_cue),
                       ("cue_count_dependent", cue_count_dependent), ("see", see)):
        if value is not None:
            parts[key] = value
    return parts


def measured(value, unit: str, sample: str, at: Optional[str] = None,
             source: str = "linux-ci", expires_days: int = ENVELOPE_DAYS,
             ref: Optional[str] = None, values: Optional[List[float]] = None):
    """A number taken from a stored artefact; `ref` says which one.

    `sample` is prose. `ref` is the checkable part: a path into the state store
    that has to resolve for the envelope to count as measured. A sample string
    with nothing behind it is the defect this field exists to prevent.
    """
    today = at or _recorded_at(ref) or _manifest_date()
    base = _dt.date.fromisoformat(today)
    expiry = (base + _dt.timedelta(days=expires_days)).isoformat()
    envelope = {"value": value, "unit": unit, "basis": "measured",
                "measured_at": today, "expires_at": expiry,
                "measured_version": VERSION, "sample": sample, "sample_ref": ref,
                "source": source, "derived_from": None}
    if values:
        # the raw sample set, so a reader can recompute the median and the range
        envelope["values"] = list(values)
    return envelope


def derived(value, unit: str, from_: List[str], expires_days: int = ENVELOPE_DAYS):
    expiry = (_dt.date.fromisoformat(_manifest_date())
              + _dt.timedelta(days=expires_days)).isoformat()
    return {"value": value, "unit": unit, "basis": "derived", "measured_at": None,
            "expires_at": expiry, "measured_version": VERSION, "sample": None,
            "sample_ref": None, "source": None, "derived_from": list(from_)}


def envelope_expired(env: dict) -> bool:
    """90 days or an engine version change, whichever comes first.

    An envelope with no recorded version is expired: the version it was measured
    under is unknown, so the version condition cannot be shown to hold.
    """
    if not isinstance(env, dict) or not env.get("expires_at"):
        return True
    if not env.get("measured_version") or env["measured_version"] != VERSION:
        return True
    try:
        return _dt.date.fromisoformat(env["expires_at"]) < _dt.date.today()
    except ValueError:
        return True


def policy(value, unit: str, rule: str, at: Optional[str] = None):
    """A number that comes from a stated rule, not from a measurement.

    `derived_from` names the rule. A policy number presented as measured or
    derived is a false number, so it gets its own basis.
    """
    return {"value": value, "unit": unit, "basis": "policy",
            "measured_at": at or _manifest_date(), "expires_at": None,
            "measured_version": VERSION, "sample": None, "sample_ref": None,
            "source": None, "derived_from": [rule]}


def tolerance_of(envelope: dict, fraction: float = TOLERANCE_FRACTION) -> dict:
    """Half the measured spread: how far a run may sit outside the range."""
    rng = envelope.get("range") or {"low": envelope["value"], "high": envelope["value"]}
    spread = float(rng["high"]) - float(rng["low"])
    # Two decimals, not one: the range is published to one, so half of it is exact
    # at two. Rounding to one decimal made the published tolerance a stand-in for
    # the number the refresh rule compares against, and a tolerance that sat a
    # half-step above half the spread only passed the gate by its slack.
    return policy(round(spread * fraction, 2), envelope["unit"],
                  f"shared contract rule: tolerance is {fraction:.0%} of the measured "
                  f"spread, here {spread} {envelope['unit']} ({rng['low']} to {rng['high']})")


def cost_envelope(samples: List[dict], unit: str, label: str,
                  ref: Optional[str] = None) -> dict:
    """Median of the sample set, with the same set's range beside it."""
    values = sorted(float(s["value"]) for s in samples if s.get("value") is not None)
    middle = len(values) // 2
    median = values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2
    latest = max((s.get("at") for s in samples if s.get("at")), default=_today())[:10]
    env = measured(round(median, 1), unit, f"{label}; median of {len(values)} ok runs",
                   at=latest, ref=ref)
    env["range"] = {"low": round(values[0], 1), "high": round(values[-1], 1)}
    env["samples"] = len(values)
    if {s.get("version") for s in samples} != {VERSION}:
        env["measured_version"] = None
        env["version_note"] = ("at least one sample came from a version that is not recorded "
                               "or not the running one, so the envelope counts as expired")
    return env


def cost_entry(operation: str, fmt: str, wall_samples: List[dict],
               size_samples: List[dict]) -> dict:
    ref = (wall_samples[0].get("ref") if wall_samples else None) or \
        f"state/cost_samples/{operation}/{fmt}"
    wall = cost_envelope(wall_samples, "ms/s", f"{operation} {fmt}", ref=ref)
    size = cost_envelope(size_samples, "KB/s", f"{operation} {fmt}", ref=ref)
    tolerance = tolerance_of(wall)
    expired = envelope_expired(wall)
    enough = wall["samples"] >= COST_MIN_SAMPLES
    state = "current" if (not expired and enough) else "unknown"
    if expired:
        note = ("envelope expired: not used as a number, the dispatcher routes on capability "
                "until an ok run measures it again")
    elif not enough:
        note = (f"only {wall['samples']} ok run(s) measured; a range needs {COST_MIN_SAMPLES}, "
                f"so the cost is unknown until then")
    else:
        note = (f"median of {wall['samples']} ok runs, range {wall['range']['low']} to "
                f"{wall['range']['high']} {wall['unit']}; refresh when a run falls outside "
                f"that range by more than {tolerance['value']}")
    entry = {"operation": operation,
            "format": fmt,
            "intent": "dub-one-track",
            "codecs": {"video": None, "audio": fmt, "subtitle": None},
            "cost": wall,
            "secondary_costs": [size],
            "tolerance": tolerance,
            "samples": measured(wall["samples"], "ok runs",
                                "the sample set behind this envelope", ref=ref,
                                values=[float(s["value"]) for s in wall_samples
                                        if s.get("value") is not None]),
            "expired": expired, "cost_state": state, "usable": state == "current",
            "note": note}
    # every envelope inside a cost entry carries the same three fields, so a
    # reader never has to special-case the derived ones
    for envelope in [entry["tolerance"], entry["samples"]] + list(entry["secondary_costs"]):
        if envelope.get("range") is None:
            envelope["range"] = {"low": envelope["value"], "high": envelope["value"]}
        if envelope.get("expires_at") is None:
            envelope["expires_at"] = wall["expires_at"]
        if envelope.get("sample_ref") is None:
            envelope["sample_ref"] = ref
    return entry


def upgrade_envelope(env: dict, expires_days: int = ENVELOPE_DAYS) -> dict:
    """Date an envelope stored before expiry dates existed, and mark it expired.

    The version that ran at the time is not recorded anywhere, so it is left null
    with the reason instead of being stamped with the current one: a freshness
    field that cannot fire is worse than one honest re-measurement.
    """
    if not isinstance(env, dict):
        return env
    out = dict(env)
    if not out.get("expires_at"):
        start = out.get("measured_at") or _manifest_date()
        try:
            base = _dt.date.fromisoformat(start)
        except ValueError:
            base = _dt.date.fromisoformat(_manifest_date())
        out["expires_at"] = (base + _dt.timedelta(days=expires_days)).isoformat()
    if "measured_version" not in out:
        out["measured_version"] = None
        out["version_note"] = ("measured before envelopes carried a version; the version "
                               "that ran is not known, so this envelope counts as expired")
    return out


COST_RULE = (
    "one cost envelope per operation and format: the value is the median of the last "
    "five ok runs, its range is the min and max of that same sample set, and the "
    "tolerance is half the range. A run whose measured cost falls outside the range "
    "widened by the tolerance triggers a refresh. An expired envelope is never used "
    "as a number: cost_state is unknown and the dispatcher routes on capability "
    "until an ok run measures it again."
)

MIN_SAMPLES = policy(COST_MIN_SAMPLES, "ok runs",
                     "shared contract rule: a range needs at least 3 ok runs")


def _language_tag(locale: str) -> str:
    language = locale.split("-")[0].lower()
    if language == "zh":
        region = locale.split("-")[1].upper() if "-" in locale else ""
        return "zh-Hans" if region in ("CN", "SG") else "zh-Hant"
    return language


def group_voices(voices) -> Dict[str, List]:
    grouped: Dict[str, List] = {}
    for voice in voices:
        grouped.setdefault(_language_tag(voice.locale), []).append(voice)
    for rows in grouped.values():
        rows.sort(key=lambda v: v.short_name)
    return grouped


class _UnavailableProvider:
    """What answers when the engine could not resolve a provider at all.

    It is never asked to probe: the degraded record is built with live false. Its name is
    the shipped provider's so the record's shape and its `needs_key` answer do not change
    with the failure - a caller reads the same keys either way.
    """

    name = "edge"

    async def list_voices(self):        # pragma: no cover - never called
        raise ProviderError("no provider could be resolved for this answer")


class Engine:
    id = ID

    def __init__(self, state_path: Optional[str] = None, provider_name: str = "edge"):
        self.state = StateStore(state_path, ID)
        self.provider_name = provider_name

    # -- manifest ---------------------------------------------------------
    def manifest(self) -> dict:
        if os.path.exists(MANIFEST_PATH):
            with open(MANIFEST_PATH, "r", encoding="utf-8") as fh:
                return json.load(fh)
        return self.build_manifest()

    def _provider(self, name: str = None):
        """A provider wired to this engine's state directory, never to its own.

        The voice catalogue cache is state, so it lives where the app put the
        state. With no state path there is no cache, and a cold start fetches.
        """
        name = name or self.provider_name
        kwargs = {}
        if str(name).lower() == "edge":
            from .providers.edge import cache_dir_beside_state
            cache = cache_dir_beside_state(self.state.path)
            if cache:
                kwargs["cache_dir"] = cache
        return get_provider(name, **kwargs)

    def _catalogue(self, provider=None) -> dict:
        """The voice counts: the shipped record, or a live query when one is passed.

        A manifest cannot be built without counts, and it will not publish invented ones.
        When the measurements carry no catalogue and no probe can answer, this refuses by
        name - `catalogue_unavailable` - instead of letting a provider error out of
        build_manifest: nothing on the app's path catches one, so the refusal is named and
        documented rather than raised as a surprise from a library. The state store's own
        catalogue is tried first, because a machine that has probed once can answer offline.
        """
        record = read_measurements()
        if provider is None:
            if record.get("catalogue"):
                self._last_catalogue = record["catalogue"]
                return record["catalogue"]
            stored = self.state.get().get("catalog") or []
            if stored:
                voices = [Voice(row["id"], row["locale"], row.get("gender", ""),
                                row["id"], row.get("provider", "edge")) for row in stored]
                genders: Dict[str, int] = {}
                for voice in voices:
                    genders[voice.gender or "unknown"] = genders.get(voice.gender or "unknown", 0) + 1
                catalogue = {"provider": "edge", "fetched_at": _today(), "voices": len(voices),
                             "by_language": {tag: len(rows)
                                             for tag, rows in group_voices(voices).items()},
                             "by_gender": genders}
                self._last_catalogue = catalogue
                return catalogue
            try:
                provider = self._provider()
                voices = asyncio.run(provider.list_voices())
            except Exception as exc:
                raise ValueError(
                    "catalogue_unavailable: measurements.json carries no catalogue, the state "
                    "store has none, and the provider could not be asked "
                    f"({type(exc).__name__}: {exc}); a manifest needs counts and this engine "
                    "will not publish invented ones") from exc
        else:
            voices = asyncio.run(provider.list_voices())
        self.state.update({"catalog": [
            {"id": v.short_name, "locale": v.locale, "gender": v.gender,
             "provider": v.provider} for v in voices], "catalog_at": _today()})
        genders: Dict[str, int] = {}
        for voice in voices:
            genders[voice.gender or "unknown"] = genders.get(voice.gender or "unknown", 0) + 1
        catalogue = {"provider": provider.name, "fetched_at": _today(),
                     "voices": len(voices),
                     "by_language": {tag: len(rows)
                                     for tag, rows in group_voices(voices).items()},
                     "by_gender": genders}
        self._last_catalogue = catalogue
        return catalogue

    def _resource_values(self) -> dict:
        """ram_mb / disk_mb_per_minute, each with the date it was measured."""
        record = read_measurements()
        resources = dict(self.state.get().get("resources") or {})
        for key, date_key in (("ram_mb", "ram_at"), ("disk_mb_per_minute", "disk_at")):
            if resources.get(key) is not None and resources.get(date_key):
                continue
            for artefact in (record.get("artefacts") or {}).values():
                values = artefact.get("values") or {}
                if key in values:
                    resources[key] = values[key]
                    resources[date_key] = artefact.get("recorded_at")
                    break
        return resources

    def build_manifest(self, provider=None) -> dict:
        # build_manifest returns a manifest. It is what the gate regenerates and what three
        # of this package's own tools call, and nothing on the app's path catches an
        # exception from it, so a package whose measurements carry no catalogue and whose
        # provider cannot be asked produces a manifest that says so rather than a raise.
        try:
            catalogue = self._catalogue(provider)
        except ValueError as exc:
            catalogue = {"provider": self.provider_name, "fetched_at": None, "voices": 0,
                         "by_language": {}, "by_gender": {}, "unavailable": str(exc)}
        provider_name = catalogue["provider"]
        counts = dict(catalogue["by_language"])
        genders = dict(catalogue["by_gender"])
        catalogue_ref = (f"file:measurements.json#artefacts.catalogue-{provider_name}-"
                         f"{catalogue['fetched_at'] or 'never'}")
        unavailable = catalogue.get("unavailable")

        def count_env(n):
            """A count that is a measurement, or a stated absence when none could be made.

            A crash became a measured zero with a sample_ref resolving to no artefact: the
            same shape as an envelope dated by the build - a number nothing measured,
            carrying evidence that cannot be checked.
            """
            if unavailable:
                return policy(0, "voices",
                              "no catalogue could be read, so no count was measured: this "
                              "zero is a placeholder and the catalogue is declared absent")
            return measured(n, "voices", f"{provider_name} catalogue", source=provider_name,
                            ref=catalogue_ref)
        languages = []
        for tag, name in PROVEN_LANGUAGES:
            languages.append({
                "tag": tag, "name": name, "proven": True,
                "voices": count_env(counts.get(tag, 0)),
                "needs_key": provider_name != "edge",
                "provider": provider_name,
            })
        resources = self._resource_values()
        ram = (measured(resources["ram_mb"], "MB",
                        "20-minute track (300 cues), peak RSS with verify",
                        at=resources["ram_at"],
                        ref=f"file:measurements.json#artefacts.resources-ram_mb-{resources['ram_at']}")
               if resources.get("ram_mb") is not None and resources.get("ram_at") else
               policy(70.7, "MB", "ceiling from the 20-minute peak RSS measured on "
                                  "26 December 2026; not re-measured here"))
        disk = disk_basis()
        # The published-files figure is lifted out of the disk block and published
        # once, at the level and under the name the contract gives it. Leaving a copy
        # in both places printed 4.1 MB/min under two names, and a reader could not
        # tell one measurement from two that happened to agree.
        published_disk = disk.pop("published_mb_per_minute")
        return {
            "contract_version": CONTRACT_VERSION,
            "id": ID,
            "name": ENGINE_NAME,
            "version": VERSION,
            "build": build_identity(),
            # what was shipped cannot say who measured; this is the machine's own identity
            "build_identity": machine_identity(),
            # The set build is a digest of, published so a consumer can recompute
            # the identity without walking a directory of its own.
            "shipped_paths": shipped_paths(),
            # What live changes. Measured, not guessed: these are the paths that differ
            # between capabilities(live=False) and capabilities(live=True) on this tree.
            # An empty list would be the claim that live changes nothing, which is false
            # here - the catalogue probe moves the languages, the cost envelopes derived
            # from it, and the timestamp. `live` itself is not listed: it is the question,
            # not an answer.
            # `operations` is not here: it is the shipped proven set, byte-identical
            # in both answers, and live-rule.md lists it among the fields that must
            # not differ. A declaration that names it is wrong in both directions.
            "live_volatile": ["$.languages", "$.languages_note", "$.voice_catalogue",
                              "$.costs_not_measured", "$.not_applicable"],
            "kind": "tts",
            "operations": [{"id": "dub", "accepts": ["subtitles"],
                            "produces": ["audio", "subtitles", "video", "structured", "text"]}],
            "accepts": [{"kind": "subtitles", "formats": ["srt", "vtt"],
                         "encodings": ["utf-8", "utf-16", "cp1256", "cp1252"],
                         "codecs": {"video": None, "audio": None, "subtitle": None},
                         "text_languages": sorted(counts)}],
            "translates": False,
            "streaming": False,
            "produces": [{"kind": "audio", "formats": ["wav", "mp3"]},
                         {"kind": "subtitles", "formats": ["srt", "vtt"]},
                         {"kind": "video", "formats": ["mp4"]},
                         {"kind": "structured", "formats": ["json"]},
                         {"kind": "text", "formats": ["md"]}],
            "languages": languages,
            "voices": {
                "total": count_env(catalogue["voices"]),
                "by_language": {tag: count_env(n) for tag, n in sorted(counts.items())},
                "by_gender": {g: count_env(n) for g, n in sorted(genders.items())},
            },
            "resources": {
                "external_binaries": EXTERNAL_BINARIES,
                # The cores figure is one, and the sentence beside it has to say what that
                # one core is doing: rendering is sequential, synthesis is not. Naming
                # max_parallel here is what keeps the two entries from drifting apart - the
                # test asserts the name appears and the measured peak equals the value.
                "cpu_cores": policy(1, "cores",
                                    "rendering runs sequentially in one process; synthesis "
                                    "issues up to max_parallel concurrent provider requests"),
                "ram_mb": ram,
                # One figure cannot describe disk use: the clips depend on how many
                # cues a track has, and two tracks of one length can differ by 2x.
                # So the manifest publishes a basis an app multiplies by its own
                # cue count, not one track's number published as the engine's.
                "disk": disk,
                # the one name for the published-files figure: the name the contract
                # gives it, and its only key anywhere in the document
                "disk_mb_per_minute": dict(published_disk),
                "network": "required",
                "gpu": False,
            },
            "licence": dict(ENGINE_LICENCE, voices=[LICENCE]),
            "providers": [{"id": provider_name, "needs_key": provider_name != "edge",
                           "note": "network service"}],
            "limits": {"max_parallel": policy(4, "concurrent requests",
                                              "the engine sends at most max_parallel "
                                              "requests at once, default 4"),
                       "max_minutes": policy(MAX_TRACK_MS // 60000, "minutes",
                                             "a track longer than this is refused before any "
                                             "work starts")},
            "cancellation": cancellation_answer(),
            "expiry_rule": EXPIRY_RULE,
            "cost_rule": COST_RULE,
            "min_samples": MIN_SAMPLES,
            "not_applicable": not_applicable(codecs=True),
            "scope_excluded": SCOPE_EXCLUDED,
            "cache": cache_answer(),
            "verification_rule": VERIFICATION_RULE,
            "audio_length_tolerance": {
                "mp3_ms": derived(AUDIO_LENGTH_TOLERANCE_MS["mp3"], "ms",
                                  ["an mp3 frame carries 1152 samples, which is 48 ms at "
                                   "24 kHz: the smallest length difference an encoder can "
                                   "add or lose"]),
                "wav_ms": derived(AUDIO_LENGTH_TOLERANCE_MS["wav"], "ms",
                                  ["a wav is sample-exact: the only slack is rounding"]),
                # The per-format derived_from entries above carry the reason with the
                # number it belongs to; this field names the rule rather than repeating it.
                "why": "format-granularity",
            },
            "does_not_establish": DOES_NOT_ESTABLISH,
            "entry": {"module": "tts_engine.contract", "factory": "engine"},
        }

    def measurements_record(self, manifest: dict) -> dict:
        """The record behind every measured number in the manifest.

        It ships beside the manifest so a reader on any machine can check what a
        number came from, and so regenerating the manifest needs no network.
        This builds the record; refresh_manifest decides where it is written.
        """
        record_now = read_measurements()
        catalogue = (getattr(self, "_last_catalogue", None)
                     or record_now.get("catalogue") or {})
        provider = catalogue.get("provider") or manifest["providers"][0]["id"]
        fetched = catalogue.get("fetched_at") or _today()
        resources = self._resource_values()
        today = _today()
        artefacts = dict(record_now.get("artefacts") or {})
        artefacts.update({
            f"catalogue-{provider}-{fetched}": {
                "kind": "provider_catalogue",
                "recorded_at": fetched,
                "evidence": (f"voice catalogue: {catalogue.get('voices')} voices, "
                             f"{len(catalogue.get('by_language') or {})} languages"),
                "how_to_reproduce": f"python -m tts_engine.cli voices --provider {provider} --json",
                "values": {"voices": catalogue.get("voices"),
                           "languages": len(catalogue.get("by_language") or {})},
            }
        })
        for key, date_key, how in (
                ("ram_mb", "ram_at",
                 "python -m tts_engine.cli dub --srt long.srt --fmt wav --verify on a "
                 "300-cue, 20-minute track; peak RSS from resource.getrusage"),
                ("disk_mb_per_minute", "disk_at",
                 "same run: total bytes in the output directory divided by minutes of track")):
            if resources.get(key) is None or not resources.get(date_key):
                continue
            artefacts[f"resources-{key}-{resources[date_key]}"] = {
                "kind": "resource_measurement",
                "recorded_at": resources[date_key],
                "evidence": f"resources.{key} at build: {resources[key]}",
                "how_to_reproduce": resources.get(key.split("_")[0] + "_how") or how,
                "values": {key: resources[key]},
            }
        state_samples = self.state.get().get("cost_samples") or []
        for fmt in sorted({row.get("format") for row in state_samples if row.get("format")}):
            rows = [row for row in state_samples if row.get("format") == fmt]
            dates = [row.get("at") for row in rows if row.get("at")]
            if not dates:
                continue
            artefact_id = f"cost-samples-dub-{fmt}-{max(dates)}"
            artefacts[artefact_id] = {
                "kind": "cost_samples",
                "recorded_at": max(dates),
                "version": max((row.get("version") or VERSION) for row in rows),
                "evidence": f"{len(rows)} ok runs in state.engines.tts.cost_samples",
                "how_to_reproduce": ("any ok dub run measures it: python -m tts_engine.cli dub "
                                     "--srt in.srt --out OUT"),
                "values": {"operation": "dub", "format": fmt,
                           "wall": [row.get("wall") for row in rows],
                           "size": [row.get("size") for row in rows]},
            }
        # No top-level run time: contract 1.4 section 5 says a run time is the
        # instrument's own clock and makes the record irreproducible, so it is not
        # shipped. The date the record was produced goes to the console instead,
        # where a reader can see it. `recorded_at` beside a number is provenance,
        # not a run time, and stays.
        print(f"measurements record written {today}")
        return {"engine": ID, "version": VERSION,
                "catalogue": catalogue, "artefacts": artefacts}

    def refresh_manifest(self, provider=None, target_dir: str = None) -> dict:
        """Regenerate the manifest and the measurements record into target_dir.

        The package directory is never written to: an installed engine may sit
        on a read-only path, and a shipped record that changes under the app is
        not a record. With no target_dir the pair lands in a fresh temporary
        directory, whose path the result names.
        """
        manifest = self.build_manifest(provider)
        target = target_dir or tempfile.mkdtemp(prefix="tts-manifest-")
        os.makedirs(target, exist_ok=True)
        written = []
        for name, payload in (("measurements.json", self.measurements_record(manifest)),
                              ("manifest.json", manifest)):
            path = os.path.join(target, name)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            # Windows refuses to replace a file another handle holds open, and an
            # indexer or a scanner holding one of these for a moment is ordinary.
            # Retried the way the state writer retries it, then raised.
            for attempt in range(5):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05)
            written.append(path)
        return {"manifest": manifest, "written": written, "target_dir": target}

    # -- capabilities -----------------------------------------------------
    def capabilities(self, live: bool = True, provider=None) -> dict:
        """A capability question returns a record. It never raises.

        The contract tells a caller to read a record, not to wrap the call in a try, so
        this function is built to keep that promise rather than to hope for it: the whole
        answer is attempted, and ANY failure to produce it - an unusable state path, an
        unreadable store, a provider that refuses in a name nobody predicted, a live probe
        that cannot be attempted at all - becomes a record with `live: false` and whatever
        catalogue could be read. Six separate failure states were measured in r36; a guard
        per line would have missed the seventh, and one guard over the answer cannot.
        """
        try:
            return self._capabilities(live=live, provider=provider)
        except Exception:
            # Nothing about the failure is hidden by the record: `live` is false, which is
            # the one thing a caller can plan around, and the languages are the proven set
            # answered without a catalogue rather than an invented one.
            return self._capabilities(live=False, provider=None, degraded=True)

    def _capabilities(self, live: bool = True, provider=None, degraded: bool = False) -> dict:
        if degraded:
            provider = _UnavailableProvider()
            stored = {}
        else:
            provider = provider or self._provider()
            stored = self.state.get()
        live_answered = bool(live)
        if live:
            # A probe cannot be attempted from inside a running loop, and creating the
            # coroutine only to find that out leaves an un-awaited one behind - a warning
            # on every run, which is how people learn to ignore warnings. The record says
            # live is false, which is the truth, and the stored catalogue answers.
            probe_skipped = False
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                live_answered = False
                probe_skipped = True
            voices = None
            if not probe_skipped:
                try:
                    voices = asyncio.run(provider.list_voices())
                except Exception:
                    # Widened deliberately from the two names that cover the shipped
                    # adapter (OSError for a blocked socket, ProviderError for its own
                    # refusals). A caller-supplied provider can refuse in any name it
                    # likes - aiohttp's connector and response errors, asyncio timeouts, a
                    # library's own exception family - and the contract promises a record,
                    # not a list of exception types the caller has to guess. A probe that
                    # fails means the answer is not live; that is all that is swallowed.
                    live_answered = False
                    voices = None
                else:
                    # The catalogue is a cache: failing to store it is not a reason to
                    # refuse a question the engine can answer. The probe succeeded, so the
                    # answer is live with the voices it returned, and the next live call
                    # tries the cache again. What is NOT swallowed is the probe itself:
                    # that failure is what turns `live` false, and it is reported there.
                    try:
                        self.state.update({"catalog": [
                            {"id": v.short_name, "locale": v.locale, "gender": v.gender,
                             "provider": v.provider} for v in voices]})
                    except Exception:
                        pass
            if voices is None:
                from .models import Voice
                voices = [Voice(row["id"], row["locale"], row.get("gender", ""),
                                row["id"], row.get("provider", provider.name))
                          for row in stored.get("catalog", [])]
        else:
            from .models import Voice
            voices = [Voice(row["id"], row["locale"], row.get("gender", ""),
                            row["id"], row.get("provider", provider.name))
                      for row in stored.get("catalog", [])]
        grouped = group_voices(voices)
        # `languages` answers one question - which languages this engine has proven -
        # and it answers it the same way live and offline: the same nine entries, the
        # same keys, the same meaning for each. Live fills `voices`; offline leaves it
        # null with the code that says why. The provider's whole catalogue is a
        # different question and lives in its own field, so probing it cannot change
        # what a proven set means or how many rows it has.
        languages = []
        # A code in both modes rather than null when the catalogue is present: a
        # null here needed a not_applicable entry, and an entry for a field the
        # gate considers present is its own failure.
        # Where the languages actually came from, never where they might have. A note that
        # says "catalogue-probed" on an answer that reports live false is a claim about a
        # probe that did not happen - the same shape as an envelope dated by the build.
        probed = bool(live) and not probe_skipped and live_answered
        if probed and grouped:
            languages_note = NOTE_CODES[0]
        elif grouped:
            languages_note = NOTE_CODES[1]
        else:
            languages_note = NOTE_CODES[2]
        for tag, name in PROVEN_LANGUAGES:
            rows = grouped.get(tag) or []
            languages.append({
                "tag": tag,
                "name": name,
                "needs_key": provider.name != "edge",
                "proven": True,
                "voices": [{"id": v.short_name, "locale": v.locale, "gender": v.gender,
                            "provider": v.provider or provider.name,
                            "needs_key": provider.name != "edge",
                            "licence": LICENCE,
                            "note": v.display_name or ""} for v in rows] if rows else None,
                # A code in both modes, because a key whose type changes with the
                # probe is a schema change: str offline and None live was exactly the
                # shape the gate's both-direction leg forbids.
                "note": ((NOTE_CODES[0] if probed else NOTE_CODES[1]) if rows
                         else NOTE_CODES[2]),
            })
        voice_catalogue = None if not grouped else [
            {"tag": tag, "voices": [
                {"id": v.short_name, "locale": v.locale, "gender": v.gender,
                 "provider": v.provider or provider.name,
                 "needs_key": provider.name != "edge", "licence": LICENCE,
                 "note": v.display_name or ""} for v in grouped[tag]]}
            for tag in sorted(grouped)]
        return {
            "contract_version": CONTRACT_VERSION,
            "engine": ID,
            "version": VERSION,
            # No timestamp here. An answer that changes on every call cannot be compared
            # with another answer, and comparing two answers is exactly what the live
            # check does. When the catalogue was probed is recorded in measurements.json
            # (catalogue.fetched_at), so nothing is lost by leaving the clock out.
            "live": live_answered,
            "translates": False,
            "streaming": False,
            "operations": [{"id": "dub", "languages": [row["tag"] for row in languages]}],
            "languages": languages,
            "languages_note": languages_note,
            "voice_catalogue": voice_catalogue,
            "costs": self._cost_entries(stored),
            "costs_not_measured": self._costs_not_measured(stored, voice_catalogue or []),
            "cost_rule": COST_RULE,
            "min_samples": MIN_SAMPLES,
            "expiry_rule": EXPIRY_RULE,
            "limits": {"max_parallel": policy(4, "concurrent requests",
                                              "the engine sends at most max_parallel "
                                              "requests at once, default 4"),
                       "max_minutes": policy(MAX_TRACK_MS // 60000, "minutes",
                                             "a track longer than this is refused before any "
                                             "work starts")},
            "state": self._state_answer(),
            "settings_state": {"configured": bool(stored),
                               "defaults": stored.get("defaults", {})},
            "cancellation": cancellation_answer(),
            "refresh_after": policy(ENVELOPE_DAYS, "days",
                                    "how long a published number stays usable: the distance "
                                    "between measured_at and expires_at on this engine's own "
                                    "envelopes"),
            "not_applicable": not_applicable(
                any(row.get("voices") is None for row in languages),
                cost_codecs=True,
                catalogue_absent=voice_catalogue is None),
            "scope_excluded": SCOPE_EXCLUDED,
        }

    # -- run --------------------------------------------------------------
    def _state_answer(self) -> dict:
        """R4: where the store is, its key, and the files the engine owns.

        Contract v1.1: `files` is one mapping from name to path, not a list.
        """
        path = self.state.path
        files = {os.path.basename(path): os.path.abspath(path)} if path else {}
        return {"store": path or None, "key": ID, "files": files}

    def run(self, job: dict, progress=None, cancel=None) -> dict:
        """Run one job and return the one result shape.

        A state file that had to be quarantined is reported in the result's
        warnings, so the app learns that measurements were lost rather than
        finding a number missing later.
        """
        outcome = self._run(job, progress=progress, cancel=cancel)
        note = self.state.take_quarantine_note()
        if note and isinstance(outcome, dict):
            outcome.setdefault("warnings", [])
            if note not in outcome["warnings"]:
                outcome["warnings"].insert(0, note)
        return outcome

    def _run(self, job: dict, progress=None, cancel=None) -> dict:
        """R8: a malformed job comes back as a failed job, never as an exception."""
        if not isinstance(job, dict):
            return result("job", "dub", "failed",
                          errors=[error("job_malformed",
                                        f"a job must be an object, not {type(job).__name__}")],
                          routing={"engine": ID, "operation": None, "provider": None,
                                   "languages": [], "cost_state": "unknown",
                                   "reason": "the job could not be read"})
        try:
            return self._run_job(job, progress=progress, cancel=cancel)
        except (AttributeError, TypeError, KeyError, IndexError) as exc:
            return result(str(job.get("job_id") or "job"), str(job.get("operation") or "dub"),
                          "failed",
                          errors=[error("job_malformed", f"{type(exc).__name__}: {exc}")],
                          warnings=["the job was malformed, so no work was done"],
                          routing={"engine": ID, "operation": job.get("operation"),
                                   "provider": None, "languages": [],
                                   "cost_state": "unknown",
                                   "reason": "the job could not be read"})

    def _read_inputs(self, job: dict, warnings: List[str]):
        """R1: `inputs` is one list of {kind, path}.

        Returns (path, error). Anything that is not that list is a failed job
        with a named code, the pre-1.1 mapping included: one shape, refused by
        name rather than tolerated.
        """
        raw = job.get("inputs")
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    return None, error(
                        "inputs_malformed",
                        f"each input must be an object with kind and path, not "
                        f"{type(item).__name__}")
                kind = str(item.get("kind") or "").strip().lower()
                path = item.get("path")
                if not kind or not isinstance(path, str) or not path:
                    return None, error(
                        "inputs_malformed",
                        f"an input carries {sorted(item)}; it needs a kind and a path")
                if kind in INPUT_KINDS:
                    return path, None
            return None, error(
                "input_missing",
                f"no subtitle input in inputs; this engine reads "
                f"{', '.join(INPUT_KINDS)} and got {[str(i.get('kind')) for i in raw]}")
        if isinstance(raw, dict):
            # One shape, not two. The mapping is the pre-1.1 shape and is refused
            # by name, so tolerance cannot creep back in.
            return None, error(
                "inputs_malformed",
                f"inputs is a mapping with {sorted(raw)}; contract v1.1 sends a list of "
                f"{{kind, path}}, and this engine reads that list only")
        if raw is None:
            return None, error("inputs_malformed", "the job carries no inputs")
        return None, error("inputs_malformed",
                           f"inputs must be a list of {{kind, path}}, not {type(raw).__name__}")

    def _run_job(self, job: dict, progress=None, cancel=None) -> dict:
        started = time.monotonic()
        job_id = job.get("job_id") or "job"
        operation = job.get("operation", "dub")
        warnings: List[str] = []
        errors: List[str] = []
        routing = {"engine": ID, "operation": operation, "provider": None,
                   "languages": [], "cost_state": "unknown",
                   "reason": "no cost measured for this job yet, so it routed on capability"}

        def emit(stage: str, done: int = 0, total: int = 1, detail: str = "") -> None:
            if stage not in PROGRESS_STAGES:
                # the same refusal dub._emit makes: one list, two entry points
                raise ValueError(f"unknown progress stage {stage!r}: PROGRESS_STAGES "
                                 f"names {', '.join(PROGRESS_STAGES)}")
            if progress is not None:
                progress({"job_id": job_id, "stage": stage, "done": done, "total": total,
                          "fraction": (done / total) if total else 0.0, "detail": detail})

        def failed(messages, status: str = "failed") -> dict:
            return result(job_id, operation, status, warnings=warnings,
                          errors=list(messages), routing=routing)

        if operation != "dub":
            return failed([error("unsupported_operation", f"unsupported operation {operation!r}")])
        why = self.state.problem()
        if why:
            return failed([error("state_path", why)])
        # Touch the store once and report what it says, whatever this run goes on to
        # do. Before this, an unreadable store was only mentioned by the runs that
        # happened to write a measurement, so a run that recorded nothing reported
        # nothing - which is how a directory sitting where the state file belongs
        # produced a clean run with no warning at all.
        self.state.get()
        note = self.state.take_quarantine_note()
        if note:
            warnings.append(note)
        subtitles, input_problem = self._read_inputs(job, warnings)
        if input_problem is not None:
            return failed([input_problem])
        if not os.path.exists(subtitles):
            return failed([error("input_missing", f"subtitles not found: {subtitles!r}")])

        missing = self.check_binaries()
        if missing:
            return failed([error("binary_missing", m) for m in missing])

        options = job.get("options") or {}
        if not isinstance(options, dict):
            return failed([error("options_malformed",
                                 f"options must be an object, not {type(options).__name__}")])
        languages_raw = options.get("languages") or []
        if not isinstance(languages_raw, list) or any(
                not isinstance(row, dict) for row in languages_raw):
            return failed([error("options_malformed",
                                 "languages must be a list of {tag, voice} objects")])
        video_source = ""
        for item in (job.get("inputs") or []):
            if isinstance(item, dict) and str(item.get("kind", "")).lower() == "video":
                candidate = item.get("path")
                if isinstance(candidate, str) and candidate:
                    video_source = candidate
        if not video_source:
            candidate = options.get("video") or ""
            if isinstance(candidate, str):
                video_source = candidate
        video_ms = None
        if video_source and not os.path.exists(video_source):
            return failed([error("input_missing", f"video not found: {video_source!r}")])
        if video_source:
            try:
                video_ms = audio.probe_duration_ms(video_source)
            except Exception as exc:
                return failed([error("video_unreadable",
                                     f"{video_source}: {type(exc).__name__}: {exc}")])
            if not video_ms:
                # ffprobe read the container and it states no duration. That is the machine
                # not having a length, not the document being wrong: a file ffprobe refuses
                # outright raises above and stays video_unreadable. The message says only
                # what happened - there is no decode in this path to claim.
                return failed([error("measure_failed",
                                     f"the length of {video_source} could not be read")])

        try:
            provider = self._provider(options.get("provider", self.provider_name))
        except Exception as exc:
            # a provider that cannot even be built is a failed job with a code
            return failed([error("provider_unavailable",
                                 f"{type(exc).__name__}: {exc}")])
        routing["provider"] = provider.name
        languages = options.get("languages") or []
        targets = [Target(item.get("tag") or item.get("language"), item.get("voice", ""))
                   for item in languages]
        routing["languages"] = [target.language for target in targets]
        if not targets:
            return failed([error("no_language", "no language requested")])

        text_language = options.get("text_language")
        if text_language:
            try:
                voices_for_text = asyncio.run(provider.list_voices())
            except Exception as exc:
                return failed([error("catalogue_unavailable",
                                     f"the voice catalogue could not be read: "
                                     f"{type(exc).__name__}: {exc}")])
            from .targets import covers as _covers
            if not any(_covers(v.locale, text_language) for v in voices_for_text):
                return failed([error(
                    "text_language_uncovered",
                    f"text language {text_language} is not covered by any voice; this "
                    f"engine speaks the text it is given and does not translate")])

        try:
            opts = DubOptions(voice="", out_dir=job.get("outputs_dir") or "out",
                          provider=provider.name,
                          fmt=options.get("format", "mp3"),
                          max_parallel=int(options.get("max_parallel", 4)),
                          total_ms=options.get("total_ms"),
                          allow_script_mismatch=bool(options.get("allow_script_mismatch", False)),
                          encoding=str(options.get("encoding") or ""),
                          video_ms=video_ms,
                          pad_video=bool(options.get("pad_video", False)),
                          max_cues=int(options.get("max_cues", MAX_CUES)),
                          max_input_bytes=int(options.get("max_input_bytes", MAX_INPUT_BYTES)),
                          job_id=job_id,
                          sync=SyncOptions(max_speed=float(options.get("max_speed", 1.6)),
                                           min_gap_ms=int(options.get("min_gap_ms", 40)),
                                           overflow_policy=options.get("overflow_policy", "report")))
        except (TypeError, ValueError) as exc:
            return failed([error("options_malformed",
                                 f"an option carries a value this engine cannot read: {exc}")])
        proven = {tag for tag, _ in PROVEN_LANGUAGES}
        unproven = sorted({t.language for t in targets if _base_tag(t.language) not in proven})
        if unproven:
            warnings.append(
                f"{', '.join(unproven)} is not one of the proven languages "
                f"({', '.join(tag for tag, _ in PROVEN_LANGUAGES)}); it ran on catalogue "
                f"support only, so placement and voice quality there are unmeasured")

        emit(STAGE_STARTING, 0, len(targets), "reading the voice catalogue")
        try:
            voices = asyncio.run(provider.list_voices())
        except Exception as exc:
            return failed([error("catalogue_unavailable",
                                 f"the voice catalogue could not be read: "
                                 f"{type(exc).__name__}: {exc}")])
        if text_language:
            # the catalogue covering the language is not the same as the voice
            # chosen for it speaking it: English and French share a script, and a
            # French voice reading English text passes a script check
            from .targets import covers as _covers
            for target in targets:
                locale = next((v.locale for v in voices if v.short_name == target.voice), "")
                if target.voice and locale and not _covers(locale, text_language):
                    return failed([error(
                        "voice_language_mismatch",
                        f"voice {target.voice!r} speaks {locale}, not the declared text "
                        f"language {text_language}; this engine speaks the text it is given "
                        f"and does not translate")])
        try:
            self.state.update({"catalog": [
                {"id": v.short_name, "locale": v.locale, "gender": v.gender,
                 "provider": v.provider} for v in voices],
                "catalog_at": _today()})
        except Exception as exc:
            warnings.append(f"the voice catalogue could not be recorded in the state store: "
                            f"{type(exc).__name__}: {exc}")

        source_end_ms = 0
        try:
            with open(subtitles, "r", encoding="utf-8", errors="replace") as fh:
                parsed = subtitles_mod.parse_subtitles(fh.read())
            # The reference is the timeline of the cues that will actually be
            # spoken: a bracket-only description is dropped before synthesis, so a
            # file whose last cue is one must not be judged against it. This
            # timeline is independent of anything the run writes afterwards.
            spoken_cues, _notes = subtitles_mod.sanitize_cues(parsed)
            source_end_ms = max((c.end_ms for c in spoken_cues), default=0)
        except Exception:
            source_end_ms = 0

        try:
            reports = asyncio.run(dub_targets(subtitles, targets, opts, provider,
                                              cancel=cancel, progress=progress))
        except RunCancelled as exc:
            partial = self._outputs_from(exc.partial, emit, warnings) if exc.partial else []
            return result(job_id, operation, "cancelled", outputs=partial,
                          warnings=warnings + [f"cancelled: {exc}"],
                          errors=[error("cancelled", str(exc))], routing=routing)
        except NoSpeakableText as exc:
            return failed([error("no_speakable_text", str(exc))])
        except VideoTooShort as exc:
            return failed([error("video_too_short", exc.detail)])
        except NoUsableAudio as exc:
            # every cue failed: the job failed, and the last good set stands
            return failed([error("no_usable_audio", str(exc))])
        except OutputBusy as exc:
            # another run holds this output directory: named, and nothing written
            return failed([error("output_busy", str(exc))])
        except SubtitleFormatError as exc:
            # a timestamp or encoding the engine refuses is named, not repaired
            return failed([error(exc.code, exc.detail)])
        except audio.MeasureFailed as exc:
            # the machine could not measure a file it had in hand: its own code, because
            # the alternative is a sentence blaming a document that plays
            return failed([error("measure_failed", str(exc))])
        except (ValueError, VoiceLanguageError, OSError, RuntimeError) as exc:
            # an input the engine cannot read is a failed job, not an exception
            return failed([error("run_failed", f"{type(exc).__name__}: {exc}")])
        except Exception as exc:   # a provider that fails unexpectedly is still a result
            return failed([error("provider_failed", f"{type(exc).__name__}: {exc}")])

        outputs: List[dict] = []
        counts = {"cues": 0, "spoken": 0, "failed": 0, "audio_ms": 0}
        measured_at = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
        placements: List[float] = []
        placement_max: List[int] = []
        report_path = None
        for position, (language, report) in enumerate(reports.items()):
            emit(STAGE_VERIFYING, position, len(reports), language)
            try:
                check = verify_dir(report["out_dir"])
            except (RuntimeError, OSError, ValueError) as exc:
                # a produced file the verifier cannot read is a failed unit, not a crash
                check = {"ok": False, "reasons": [f"the produced files could not be "
                                                  f"verified: {type(exc).__name__}: {exc}"],
                         "onset_offset_ms": {"mean_abs": None, "max_abs": None}}
            if check["onset_offset_ms"]["mean_abs"] is not None:
                placements.append(check["onset_offset_ms"]["mean_abs"])
            if check["onset_offset_ms"]["max_abs"] is not None:
                placement_max.append(check["onset_offset_ms"]["max_abs"])
            totals = report["totals"]
            counts["cues"] += totals["cues"]
            counts["spoken"] += totals["spoken"]
            counts["failed"] += totals["failed"]
            counts["audio_ms"] += totals["total_ms"]
            warnings.extend(report["warnings"])
            expected = {"sample_rate": report.get("sample_rate", 48000),
                        "total_ms": report["totals"]["total_ms"],
                        "cues": report["totals"].get("srt_expected_cues")}
            for key, relative in report["files"].items():
                path = os.path.join(report["out_dir"], relative)
                # One canonical report per format: the JSON is the report the app
                # reads, and the Markdown rendering is its own kind, so a consumer
                # that wants "the report" has exactly one answer per format.
                # Contract 1.2: a slot is (kind, language) and holds one file.
                # `report` is not a file kind at all: the report travels inside
                # this result. The JSON is the structured copy, the Markdown the
                # text one, and there is exactly one of each per language.
                kind = {"mp3": "audio", "wav": "audio", "srt": "subtitles",
                        "words_vtt": "subtitles", "report_json": "structured",
                        "report_md": "text"}.get(key, "other")
                # verified means this file was read back and parsed just now
                back = readback(path, kind, expected)
                if not back["ok"]:
                    errors.append(error("readback", f"{language} {key}: {back['detail']}"))
                fmt = os.path.splitext(path)[1].lstrip(".")
                primary_fmt = (opts.fmt if kind == "audio"
                               else PRIMARY_FORMAT.get(kind) or fmt)
                primary_key = opts.fmt if kind == "audio" else PRIMARY_KEY.get(kind, "")
                primary_path = (os.path.join(report["out_dir"],
                                             report["files"].get(primary_key, ""))
                                if primary_key else "")
                outputs.append({"kind": kind, "path": path,
                                "size_bytes": (os.path.getsize(path)
                                               if os.path.exists(path) else 0),
                                "format": fmt,
                                # contract 1.2: a slot is (kind, language) and holds
                                # one primary; another format in the same slot is an
                                # alternate, so the app cannot mistake one for the other
                                "primary": fmt == primary_fmt,
                                # contract 1.3: an alternate names the path of its
                                # slot's primary, and that path is in this run's outputs
                                **({"alternate_of": primary_path}
                                   if fmt != primary_fmt and primary_path else {}),
                                "language": language, "voice": report["voice"],
                                "verified": back["ok"], "readback": back["detail"],
                                # exactly what was established, and nothing more
                                "checks": list(back.get("checks") or [])})
            if not check["ok"]:
                errors.append(error("verify", f"{language}: " + "; ".join(check["reasons"])))
            # A second reference the run cannot edit: the subtitle timeline it was
            # given. A track shorter than its own last cue is missing speech,
            # whatever the report says about itself.
            delivered = os.path.join(report["out_dir"], report["files"]["wav"])
            try:
                delivered_ms = audio.probe_duration_ms(delivered)
            except Exception:
                delivered_ms = 0
            if source_end_ms and delivered_ms and delivered_ms + AUDIO_TOLERANCE_MS < source_end_ms:
                errors.append(error(
                    "track_shorter_than_source",
                    f"{language}: the track is {delivered_ms} ms and the subtitles it was "
                    f"given run to {source_end_ms} ms, so at least one cue's speech is not in "
                    f"the file"))
            if check.get("srt_text_matches"):
                for output in outputs:
                    if (output.get("language") == language
                            and output.get("kind") == "subtitles"
                            and output.get("format") == "srt"
                            and "text_matches_report" not in output["checks"]):
                        output["checks"].append("text_matches_report")
            if report_path is None:
                report_path = os.path.join(report["out_dir"], report["files"]["report_json"])
            if video_source:
                emit(STAGE_MUXING, position, len(reports), f"{language}: carrying the dub onto the video")
                stem = os.path.splitext(os.path.basename(report["files"]["wav"]))[0]
                video_out = os.path.join(report["out_dir"], f"{stem}.mp4")
                pad_ms = 0
                if video_ms and report["totals"]["total_ms"] > video_ms:
                    if not opts.pad_video:
                        # the estimate said it would fit and it did not: a late
                        # catch, with its own code, so the app can tell the two
                        # cases apart in front of a person
                        errors.append(error(
                            "video_shorter_than_dub",
                            f"{language}: the picture is {video_ms / 1000:.1f} s and the dub "
                            f"measures {report['totals']['total_ms'] / 1000:.1f} s; the "
                            f"estimate said it would fit"))
                        continue
                    pad_ms = report["totals"]["total_ms"] - video_ms
                    warnings.append(
                        f"{language}: the picture was padded by {pad_ms / 1000:.1f} s to carry "
                        f"the dub (options.pad_video): the last frame is held, which edits the "
                        f"picture")
                try:
                    mux_dub(video_source, report["files"].get("mp3") or report["files"]["wav"],
                            video_out, mode=options.get("mux_mode", "replace"),
                            original_gain_db=float(options.get("original_gain_db", -12.0)),
                            pad_picture_ms=pad_ms)
                    back = readback(video_out, "video",
                                    {"duration_ms": report["totals"]["total_ms"]})
                except Exception as exc:
                    errors.append(error("mux", f"{language}: {type(exc).__name__}: {exc}"))
                    continue
                if not back["ok"]:
                    errors.append(error("readback", f"{language} video: {back['detail']}"))
                # Length says nothing about whose voice is in the file: a video
                # carrying the original audio has the right duration and the wrong
                # language. Compare the track itself with the dub that was muxed.
                dub_audio = report["files"].get("mp3") or report["files"]["wav"]
                try:
                    match = fingerprints_match(
                        track_fingerprint(os.path.join(report["out_dir"], dub_audio)),
                        track_fingerprint(video_out))
                except Exception as exc:
                    match = {"match": False,
                             "detail": f"the tracks could not be compared: {exc}"}
                if not match["match"]:
                    errors.append(error(
                        "video_audio_mismatch",
                        f"{language}: the audio inside the video is not the dub that was "
                        f"muxed ({match['detail']})"))
                # The delivered set includes the video: the report lists it, so a
                # standalone verifier can re-check the same file the app will play.
                try:
                    report_file = os.path.join(report["out_dir"], report["files"]["report_json"])
                    with open(report_file, "r", encoding="utf-8") as fh:
                        delivered = json.load(fh)
                    delivered.setdefault("files", {})["video"] = os.path.basename(video_out)
                    with open(report_file, "w", encoding="utf-8") as fh:
                        json.dump(delivered, fh, ensure_ascii=False, indent=2)
                except Exception as exc:
                    warnings.append(f"the report could not be updated with the video file "
                                    f"name: {type(exc).__name__}: {exc}")
                outputs.append({"kind": "video", "path": video_out,
                                "size_bytes": (os.path.getsize(video_out)
                                               if os.path.exists(video_out) else 0),
                                "format": "mp4", "primary": True,
                                "language": language, "voice": report["voice"],
                                "verified": back["ok"], "readback": back["detail"],
                                # exactly what was established, and nothing more
                                "checks": list(back.get("checks") or [])})
        wall_ms = int((time.monotonic() - started) * 1000)
        day = measured_at[:10]
        metrics = {
            "cues": measured(counts["cues"], "cues",
                             "cues in the subtitle input of this run", at=day),
            "spoken": measured(counts["spoken"], "cues",
                               "cues the provider spoke in this run", at=day),
            "failed": measured(counts["failed"], "cues",
                               "cues that failed in this run", at=day),
            "audio_ms": measured(counts["audio_ms"], "ms",
                                 "total track length of this run", at=day),
            "wall_ms": measured(wall_ms, "ms", "wall clock of this run", at=day),
        }
        if placements:
            metrics["placement_mean_ms"] = measured(
                round(sum(placements) / len(placements), 1), "ms",
                "mean absolute onset offset over this run's cues", at=day)
        if placement_max:
            metrics["placement_max_ms"] = measured(
                max(placement_max), "ms",
                "largest absolute onset offset in this run", at=day)
        status = "ok" if not errors and counts["failed"] == 0 else "failed"

        # The state store is the app's file and it can be busy. A run that
        # delivered must not raise because it could not record its own cost: the
        # files are already published. So this happens once, inside the result,
        # and a failure becomes a warning with a code instead of an exception.
        stored = self.state.get()
        samples = self._cost_samples(stored)
        flat = [row for rows in samples.values() for row in rows]
        # Only an ok run measures a cost: a failed run's wall time covers work
        # that produced nothing usable, and would inflate the envelope.
        if counts["audio_ms"] > 0 and status == "ok":
            per_second = round(wall_ms / (counts["audio_ms"] / 1000.0), 1)
            audio_bytes = sum(o["size_bytes"] for o in outputs
                              if o["kind"] == "audio" and o["format"] == opts.fmt)
            size_kb = round(audio_bytes / 1024.0 / (counts["audio_ms"] / 1000.0), 1)
            same = [r for r in samples.get(("dub", opts.fmt), [])
                    if r.get("operation") == "dub"]
            same.append({"operation": "dub", "format": opts.fmt, "wall": per_second,
                         "size": size_kb, "at": measured_at[:10],
                         "version": VERSION})
            samples[("dub", opts.fmt)] = same[-COST_SAMPLE_LIMIT:]
            flat = [row for rows in samples.values() for row in rows]
        stored_after = dict(stored)
        stored_after["cost_samples"] = flat
        costs = self._cost_entries(stored_after)
        try:
            self.state.update({"cost_samples": flat, "costs": costs,
                               "last_run": {"job_id": job_id, "status": status,
                                            "wall_ms": wall_ms, "audio_ms": counts["audio_ms"],
                                            "at": measured_at}})
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            code = ("state_lock_timeout" if "state_lock_timeout" in detail else
                    "state_unreadable" if "state_unreadable" in detail else "state_write")
            warnings.append(
                f"{code}: the run finished and its files are in place, but the cost of this "
                f"run was not recorded in the state store ({detail})")
        primaries = {}
        for output in outputs:
            if not output.get("primary"):
                continue
            slot = (output["kind"], output.get("language") or "")
            if slot in primaries:
                errors.append(error(
                    "output_slot_duplicate",
                    f"{slot[0]}/{slot[1] or '-'}: two primary files claim one slot "
                    f"({primaries[slot]} and {output['path']}); contract 1.2 allows one "
                    f"primary per (kind, language)"))
            primaries[slot] = output["path"]
        if errors:
            status = "failed"
        entry = next((c for c in costs if c.get("format") == opts.fmt), None)
        if entry:
            routing["cost_state"] = entry["cost_state"]
            routing["reason"] = f"{entry['cost_state']} cost for {opts.fmt}: {entry['note']}"
        emit(STAGE_DONE, len(reports), len(reports))
        return result(job_id, operation, status, outputs=outputs, metrics=metrics,
                      warnings=warnings, errors=errors, report=report_path, routing=routing)

    def _outputs_from(self, reports: dict, emit, warnings: List[str]) -> List[dict]:
        """The files a cancelled run finished before it was stopped."""
        outputs: List[dict] = []
        for language, report in (reports or {}).items():
            for key, relative in report.get("files", {}).items():
                path = os.path.join(report["out_dir"], relative)
                if not os.path.exists(path):
                    continue
                # One canonical report per format: the JSON is the report the app
                # reads, and the Markdown rendering is its own kind, so a consumer
                # that wants "the report" has exactly one answer per format.
                # Contract 1.2: a slot is (kind, language) and holds one file.
                # `report` is not a file kind at all: the report travels inside
                # this result. The JSON is the structured copy, the Markdown the
                # text one, and there is exactly one of each per language.
                kind = {"mp3": "audio", "wav": "audio", "srt": "subtitles",
                        "words_vtt": "subtitles", "report_json": "structured",
                        "report_md": "text"}.get(key, "other")
                # A cancelled run stopped before these files were read back, so the
                # flag says so. `verified` means one thing everywhere in this engine:
                # the file was read from disk and compared with what the run wrote.
                # A file that was produced and never read is not verified, and a
                # sentence saying it was produced before the cancel is not evidence.
                outputs.append({"kind": kind, "path": path,
                                "size_bytes": os.path.getsize(path),
                                "format": os.path.splitext(path)[1].lstrip("."),
                                "language": language, "voice": report.get("voice"),
                                "verified": False,
                                "checks": [],
                                "readback": "not read back: the run was cancelled before "
                                            "verification"})
        return outputs

    # -- cost envelopes ---------------------------------------------------
    def _cost_samples(self, stored: dict) -> Dict[tuple, List[dict]]:
        """Every ok-run measurement on record, grouped by operation and format.

        Rows come from the state store when it has them, and otherwise from the
        shipped measurement record, which keeps its own artefact reference.
        """
        rows = stored.get("cost_samples")
        if rows is None:
            # migrate envelopes stored before ranges existed: one sample each
            rows = []
            for c in stored.get("costs") or []:
                wall = c.get("cost") or c.get("wall_ms_per_unit") or {}
                size = (c.get("secondary_costs") or [c.get("size_kb_per_unit") or {}])[0]
                if wall.get("value") is None:
                    continue
                rows.append({"operation": c.get("operation"), "format": c.get("format"),
                             "wall": wall.get("value"), "size": size.get("value"),
                             "at": wall.get("measured_at"),
                             "version": wall.get("measured_version"),
                             "ref": wall.get("sample_ref")})
        if not rows:
            rows = self._shipped_cost_rows()
        for row in rows:
            row.setdefault("ref", f"state/cost_samples/{row.get('operation')}/{row.get('format')}")
        grouped: Dict[tuple, List[dict]] = {}
        for row in rows:
            grouped.setdefault((row.get("operation"), row.get("format")), []).append(row)
        return grouped

    def _shipped_cost_rows(self) -> List[dict]:
        """Cost samples recorded in measurements.json, for a machine with none."""
        record = read_measurements()
        rows: List[dict] = []
        for artefact_id, artefact in (record.get("artefacts") or {}).items():
            if artefact.get("kind") != "cost_samples":
                continue
            values = artefact.get("values") or {}
            for wall, size in zip(values.get("wall") or [], values.get("size") or []):
                rows.append({"operation": values.get("operation", "dub"),
                             "format": values.get("format", "mp3"),
                             "wall": wall, "size": size,
                             "at": artefact.get("recorded_at"),
                             "version": artefact.get("version", VERSION),
                             "ref": f"file:measurements.json#artefacts.{artefact_id}"})
        return rows

    def _costs_not_measured(self, stored: dict, languages: List[dict]) -> List[dict]:
        """Every member with no measured cost, named, so nobody has to count gaps."""
        samples = self._cost_samples(stored)
        measured_formats = {fmt for (op, fmt) in samples if op == "dub"}
        measured_providers = {row.get("provider") for rows in samples.values() for row in rows}
        missing: List[dict] = []
        for kind in ("wav", "mp3"):
            if kind not in measured_formats:
                missing.append({"kind": "format", "operation": "dub", "format": kind,
                                "reason": "no ok run has produced this format yet; the next "
                                          "one measures it"})
        if "tone" not in measured_providers:
            missing.append({"kind": "provider", "operation": "dub", "provider": "tone",
                            "reason": "offline test provider used by the tests; it is not a "
                                      "shipping path, so no cost is measured for it"})
        proven = {tag for tag, _ in PROVEN_LANGUAGES}
        for row in languages:
            # The rows are catalogue entries now: a language the provider covers that
            # is not one of the proven nine has no measured cost, and is named here.
            if row.get("tag") not in proven:
                missing.append({"kind": "language", "operation": "dub", "language": row["tag"],
                                "reason": "the catalogue covers this language, but no "
                                          "nine-language run has measured placement or voice "
                                          "quality in it"})
        return missing

    def _cost_entries(self, stored: dict) -> List[dict]:
        entries = []
        for (operation, fmt), rows in self._cost_samples(stored).items():
            wall = [{"value": r.get("wall"), "at": r.get("at"), "version": r.get("version"),
                     "ref": r.get("ref")}
                    for r in rows if r.get("wall") is not None]
            size = [{"value": r.get("size"), "at": r.get("at"), "version": r.get("version"),
                     "ref": r.get("ref")}
                    for r in rows if r.get("size") is not None]
            if not wall:
                continue
            entries.append(cost_entry(operation or "dub", fmt, wall, size))
        return entries

    # -- conformance ------------------------------------------------------
    def check_binaries(self) -> List[str]:
        """External tools this engine needs, resolved and versioned before a job.

        The check resolves the same executable the audio layer will run
        (TTS_FFMPEG / TTS_FFPROBE, then PATH), asks it for its version, and
        compares that against the declared minimum. A binary that is present but
        too old is refused by name, and one that is configured but not on PATH
        is accepted, because that is the one the run will actually use.
        """
        problems = []
        for binary in EXTERNAL_BINARIES:
            path = audio.resolve_tool(binary["name"])
            if not path:
                problems.append(
                    f"{binary['name']} {binary['min_version']} or newer is required and was "
                    f"not found on PATH or through "
                    f"{'TTS_FFMPEG' if binary['name'] == 'ffmpeg' else 'TTS_FFPROBE'}; "
                    f"install it: {binary['install']}")
                continue
            version = audio.tool_version(path)
            if version is None:
                problems.append(
                    f"{binary['name']} at {path} did not answer -version, so its version "
                    f"cannot be confirmed against the required {binary['min_version']}")
                continue
            if _version_tuple(version) < _version_tuple(binary["min_version"]):
                problems.append(
                    f"{binary['name']} at {path} is version {version}, older than the "
                    f"required {binary['min_version']}; install it: {binary['install']}")
        return problems

    def conformance_checks(self) -> List[dict]:
        """The shared conformance test can call this and read the answers."""
        manifest = self.manifest()
        caps = self.capabilities(live=False)
        checks = []

        def add(name, ok, detail=""):
            checks.append({"check": name, "ok": bool(ok), "detail": detail})

        add("manifest_present", bool(manifest.get("id")), manifest.get("id", ""))
        add("manifest_generated_from_code",
            manifest.get("version") == VERSION and
            [l["tag"] for l in manifest.get("languages", [])] == [t for t, _ in PROVEN_LANGUAGES])
        add("numbers_enveloped", not list(_bare_numbers(manifest)) and not list(_bare_numbers(caps)))
        add("scope_excluded_has_reasons",
            isinstance(manifest.get("scope_excluded"), list)
            and all(isinstance(row, dict) and row.get("field") and row.get("reason")
                    for row in manifest.get("scope_excluded") or []))
        add("not_applicable_has_reasons",
            all(isinstance(v, str) and v for v in manifest.get("not_applicable", {}).values()))
        add("streaming_declared", manifest.get("streaming") is False and caps.get("streaming") is False)
        add("translates_declared", manifest.get("translates") is False)
        add("text_languages_declared",
            bool(manifest.get("accepts") and manifest["accepts"][0].get("text_languages")))
        add("external_binaries_declared", bool(manifest["resources"].get("external_binaries")))
        add("cancellation_declared",
            bool(manifest.get("cancellation", {}).get("granularity")) and
            bool(caps.get("cancellation", {}).get("worst_case_ms")))
        add("costs_have_range_expiry_and_tolerance",
            all(c.get("tolerance") and (c.get("cost") or {}).get("expires_at")
                and "low" in ((c.get("cost") or {}).get("range") or {})
                and c.get("cost_state") in ("current", "unknown")
                for c in caps.get("costs", [])) if caps.get("costs") else True)
        add("refresh_after_declared", bool(caps.get("refresh_after")))
        add("expiry_rule_declared", manifest.get("expiry_rule") == EXPIRY_RULE
            and caps.get("expiry_rule") == EXPIRY_RULE)
        add("cost_rule_declared", isinstance(manifest.get("cost_rule"), str)
            and isinstance(caps.get("cost_rule"), str)
            and manifest.get("cost_rule") == caps.get("cost_rule") == COST_RULE
            and isinstance(manifest.get("min_samples"), dict)
            and isinstance(caps.get("min_samples"), dict))
        add("basis_values_allowed",
            all(env["basis"] in ("measured", "derived", "policy")
                for env in _envelopes(manifest)) and
            all(env["basis"] in ("measured", "derived", "policy")
                for env in _envelopes(caps)))
        add("policy_numbers_name_their_rule",
            all(env.get("derived_from") and all(isinstance(r, str) and r for r in env["derived_from"])
                for env in list(_envelopes(manifest)) + list(_envelopes(caps))
                if env["basis"] == "policy"))
        add("absent_costs_named", _absent_costs_are_named(manifest, caps))
        add("samples_name_a_real_artefact",
            not sample_ref_problems(self.state.get(), [manifest, caps]))
        add("envelopes_carry_version",
            all(env.get("measured_version") == VERSION
                for env in [manifest["resources"]["cpu_cores"], caps["refresh_after"]]))
        add("state_under_own_key", isinstance(self.state.get(), dict))
        return checks


def _envelopes(node):
    if isinstance(node, dict):
        if "value" in node and "basis" in node:
            yield node
            return
        for value in node.values():
            yield from _envelopes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _envelopes(value)


def resolve_sample_ref(stored: dict, ref: Optional[str]) -> str:
    """Why a measured envelope's `sample_ref` does not resolve, or '' when it does.

    A measured number has to name an artefact that actually exists: the sample
    rows, the catalogue rows, or a stored resource with the date it was taken.
    """
    if not ref:
        return "a measured envelope must name a stored artefact in sample_ref"
    ref = str(ref)
    if ref.startswith("file:"):
        name, _, artefact_id = ref[len("file:"):].partition("#")
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            return f"{ref} names {name}, which is not shipped"
        try:
            with open(path, "r", encoding="utf-8") as fh:
                record = json.load(fh)
        except (OSError, ValueError) as exc:
            return f"{ref} cannot be read: {exc}"
        artefact = (record.get("artefacts") or {}).get(artefact_id)
        if artefact is None and artefact_id.startswith("artefacts."):
            artefact = (record.get("artefacts") or {}).get(artefact_id.split(".", 1)[1])
        if not artefact:
            return f"{ref} names no artefact in {name}"
        for key in ("recorded_at", "evidence", "how_to_reproduce"):
            if not artefact.get(key):
                return f"{ref} has no {key}"
        return ""
    parts = ref.split("/")
    if len(parts) < 2 or parts[0] != "state":
        return f"unknown artefact reference {ref!r}"
    if parts[1] == "cost_samples" and len(parts) == 4:
        rows = [r for r in stored.get("cost_samples") or []
                if r.get("operation") == parts[2] and r.get("format") == parts[3]]
        if not rows:
            return f"{ref} has no rows"
        if not all(r.get("at") for r in rows):
            return f"{ref} has rows with no date"
        return ""
    if parts[1] == "catalog" and len(parts) == 3:
        if not stored.get("catalog"):
            return f"{ref} has no catalogue rows"
        if not stored.get("catalog_at"):
            return f"{ref} has no fetch date"
        return ""
    if parts[1] == "resources" and len(parts) == 3:
        date_key = {"ram_mb": "ram_at", "disk_mb_per_minute": "disk_at"}.get(parts[2])
        resources = stored.get("resources") or {}
        if resources.get(parts[2]) is None:
            return f"{ref} has no stored value"
        if not date_key or not resources.get(date_key):
            return f"{ref} has no measurement date"
        return ""
    return f"unknown artefact reference {ref!r}"


def sample_ref_problems(stored: dict, documents: List[dict]) -> List[dict]:
    """Every measured envelope whose artefact does not resolve."""
    problems = []
    for document in documents:
        for env in _envelopes(document):
            if env.get("basis") != "measured":
                continue
            why = resolve_sample_ref(stored, env.get("sample_ref"))
            if why:
                problems.append({"ref": env.get("sample_ref"), "problem": why,
                                 "sample": env.get("sample")})
    return problems


def _absent_costs_are_named(manifest: dict, caps: dict) -> bool:
    measured = {(c.get("operation"), c.get("format")) for c in caps.get("costs", [])}
    named = {(row.get("operation"), row.get("format"))
             for row in caps.get("costs_not_measured", []) if row.get("kind") == "format"}
    for produced in manifest.get("produces", []):
        if produced.get("kind") != "audio":
            continue
        for fmt in produced.get("formats", []):
            if ("dub", fmt) not in measured and ("dub", fmt) not in named:
                return False
    return True


def _base_tag(tag: str) -> str:
    """The proven list is per language, not per region: ar-EG is proven as ar."""
    tag = (tag or "").strip()
    if tag.lower().startswith("zh"):
        return "zh-Hans" if tag.lower() in ("zh", "zh-cn", "zh-sg", "zh-hans") else "zh-Hant"
    return tag.split("-")[0].lower()


def _bare_numbers(node, path="$"):
    if isinstance(node, dict):
        if "value" in node and "basis" in node:
            return
        for key, value in node.items():
            if key == "contract_version":
                continue
            yield from _bare_numbers(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _bare_numbers(value, f"{path}[{i}]")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield path, node


def read_measurements() -> dict:
    """The shipped record behind the measured numbers, or an empty one."""
    try:
        with open(MEASUREMENTS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def error(code: str, detail: str) -> dict:
    """A failure the app can branch on: a stable code and a readable detail."""
    return {"code": code, "detail": detail}


def result(job_id: str, operation: str, status: str, outputs=None, metrics=None,
           warnings=None, errors=None, report=None, routing=None,
           verification_rule: str = None) -> dict:
    """The one shape every run returns, including the early refusals (R7)."""
    return {"contract_version": CONTRACT_VERSION,
            "verification_rule": verification_rule or VERIFICATION_RULE,
            "job_id": job_id, "engine": ID, "operation": operation, "status": status,
            "outputs": outputs or [], "metrics": metrics or {},
            "warnings": warnings or [], "errors": errors or [], "report": report,
            "not_applicable": not_applicable(),
            "scope_excluded": SCOPE_EXCLUDED,
            "routing": routing or {"engine": ID, "operation": operation}}


def engine(**kwargs) -> Engine:
    return Engine(**kwargs)
