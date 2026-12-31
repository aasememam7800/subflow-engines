"""Tests for the formats engine.

The parsing tests use real captured FFmpeg listings, so a change that breaks
the fixed-width parsing fails here instead of silently producing an empty
capability table. The behavioural tests generate real media with the local
FFmpeg and check the engine's answers against what the tool actually does.
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from formats_engine.api import DECISION_SCHEMA, Engine, EngineUnavailable, decide  # noqa: E402
from formats_engine.audit import (  # noqa: E402
    EXCLUDED_MUXERS, FAILED, VERIFIED, WRITTEN_UNREADABLE, AuditResult, _decodes,
    _encoder_from_log, _verify, run_audit, stale_exclusions, summarise, write_results,
)
from formats_engine.catalog import (  # noqa: E402
    Catalog, CodecChoice, build_catalog, catalog_from_dict,
)
from formats_engine.ffmpeg import Binaries, locate  # noqa: E402
from formats_engine.inventory import (  # noqa: E402
    CodecEntry, FormatEntry, Inventory, is_hardware_encoder, parse_codecs,
    parse_format_help, parse_formats,
)
from formats_engine.plan import audit_index, plan_transcode  # noqa: E402
from formats_engine.probe import probe_file  # noqa: E402
from formats_engine import probe as probe_module  # noqa: E402
from formats_engine.report import build_report, merge_audits  # noqa: E402
from formats_engine import api  # noqa: E402
from formats_engine import contract  # noqa: E402
from formats_engine.api import RUN_ERROR_CODES  # noqa: E402
import formats_engine  # noqa: E402

PACKAGE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "formats_engine"
)
API_DOC = os.path.join(os.path.dirname(PACKAGE_DIR), "docs", "API.md")


def documented_reason_codes(path: str = API_DOC) -> set[str]:
    """The reason codes in the decision table in docs/API.md."""

    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    codes, inside = set(), False
    for line in text.splitlines():
        # Only the reason table is a vocabulary. Other tables in the document
        # (cost fields, for one) are not codes and must not be read as any.
        if line.startswith("## Reason codes"):
            inside = True
            continue
        if inside and line.startswith("## "):
            break
        if inside and line.startswith("| `") and line.count("|") >= 3:
            codes.add(line.split("`")[1])
    return codes


def documented_run_error_codes(path: str = API_DOC) -> set[str]:
    """The run error codes in their own table in docs/API.md."""

    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    codes = set()
    inside = False
    for line in lines:
        if line.startswith("## Run error codes"):
            inside = True
            continue
        if inside and line.startswith("## "):
            break
        if inside and line.startswith("| `") and line.count("|") >= 3:
            codes.add(line.split("`")[1])
    return codes


def _is_code(text: str) -> bool:
    """A refusal is a token like input_no_subtitle, not a sentence.

    A sentence under a `reason` key is written for a person - the cost notes
    name a measurement, not a refusal - and the table in docs/API.md lists
    codes, so sentences are not collected here.
    """

    return bool(text) and " " not in text


def source_reason_codes(package_dir: str = PACKAGE_DIR) -> set[str]:
    """Every string the package itself uses as a status reason or a refusal.

    Read out of the source rather than kept as a list here, so that renaming a
    reason in the code without changing the documentation fails the contract
    test instead of passing it.
    """

    codes: set[str] = set()
    for name in sorted(os.listdir(package_dir)):
        if not name.endswith(".py"):
            continue
        path = os.path.join(package_dir, name)
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if (
                        keyword.arg in ("reason", "refusal")
                        and isinstance(keyword.value, ast.Constant)
                        and isinstance(keyword.value.value, str)
                        and _is_code(keyword.value.value)
                    ):
                        codes.add(keyword.value.value)
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if (
                        isinstance(key, ast.Constant)
                        and key.value in ("reason", "refusal")
                        and isinstance(value, ast.Constant)
                        and isinstance(value.value, str)
                        and _is_code(value.value)
                    ):
                        codes.add(value.value)
    return codes

FORMATS_SAMPLE = """File formats:
 D.. = Demuxing supported
 .E. = Muxing supported
 ..d = Is a device
 ---
 D   3dostr          3DO STR
  E  3g2             3GP2 (3GPP2 file format)
 D   4xm             4X Technologies
 D   a64             a64 - video for Commodore 64
  E  matroska        Matroska
 D   matroska,webm   Matroska / WebM
 DE  ac3             raw AC-3
  E  image2          image2 sequence
 D d lavfi           Libavfilter virtual input device
"""

DECODERS_SAMPLE = """Decoders:
 V..... = Video
 A..... = Audio
 S..... = Subtitle
 .F.... = Frame-level multithreading
 ------
 V.....  012v                 Uncompressed 4:2:2 12-bit
 A....D  aac                  AAC (Advanced Audio Coding)
 A..X.D  vorbis               Vorbis
 S.....  subrip               SubRip subtitle
"""

ENCODERS_SAMPLE = """Encoders:
 V..... = Video
 A..... = Audio
 S..... = Subtitle
 ------
 A....D libmp3lame           libmp3lame MP3 (MPEG audio layer 3)
 A....D pcm_s16le            PCM signed 16-bit little-endian
 A..X.D vorbis               Vorbis
 S..... webvtt               WebVTT subtitle
"""

MUXER_HELP = """Muxer matroska [Matroska]:
    Common extensions: mkv.
    Mime type: video/x-matroska.
    Default video codec: h264.
    Default audio codec: vorbis.
    Default subtitle codec: ass.
"""


def fake_binaries() -> Binaries:
    return Binaries(ffmpeg="/fake/ffmpeg", ffprobe="/fake/ffprobe",
                    version="test", configuration="")


def fake_catalog(encoders=("pcm_s16le", "flac", "libmp3lame")) -> Catalog:
    formats = (
        FormatEntry(("wav",), demux=True, mux=True),
        FormatEntry(("flac",), demux=True, mux=True),
        FormatEntry(("mp3",), demux=True, mux=True),
    )
    inventory = Inventory(
        formats=formats,
        decoders=(CodecEntry("pcm_s16le", "audio", False, ""),),
        encoders=tuple(CodecEntry(name, "audio", False, "") for name in encoders),
        muxer_info={
            "wav": {"extensions": "wav", "audio": "pcm_s16le"},
            "flac": {"extensions": "flac", "audio": "flac"},
            "mp3": {"extensions": "mp3", "audio": "libmp3lame"},
        },
        demuxer_info={"wav": {"extensions": "wav"}},
    )
    return Catalog(binaries=fake_binaries(), inventory=inventory)


def fake_catalog_with(
    formats=(FormatEntry(("wav",), demux=True, mux=True),
             FormatEntry(("flac",), demux=True, mux=True),
             FormatEntry(("mp3",), demux=True, mux=True)),
    muxer_info=None,
    encoders=("pcm_s16le", "flac", "libmp3lame"),
) -> Catalog:
    if muxer_info is None:
        muxer_info = {
            "wav": {"extensions": "wav", "audio": "pcm_s16le"},
            "flac": {"extensions": "flac", "audio": "flac"},
            "mp3": {"extensions": "mp3", "audio": "libmp3lame"},
        }
    inventory = Inventory(
        formats=formats,
        decoders=(CodecEntry("pcm_s16le", "audio", False, ""),),
        encoders=tuple(
            entry if isinstance(entry, CodecEntry)
            else CodecEntry(entry, "audio", False, "")
            for entry in encoders
        ),
        muxer_info=muxer_info,
        demuxer_info={"wav": {"extensions": "wav"}},
    )
    return Catalog(binaries=fake_binaries(), inventory=inventory)


class ParsingTests(unittest.TestCase):
    def test_formats_flags_and_names(self):
        entries = {entry.name: entry for entry in parse_formats(FORMATS_SAMPLE)}
        self.assertNotIn("=", entries)
        self.assertTrue(entries["3dostr"].demux)
        self.assertFalse(entries["3dostr"].mux)
        self.assertFalse(entries["3g2"].demux)
        self.assertTrue(entries["3g2"].mux)
        self.assertTrue(entries["ac3"].demux and entries["ac3"].mux)
        demux_only = [
            entry for entry in parse_formats(FORMATS_SAMPLE)
            if entry.names == ("matroska", "webm")
        ]
        self.assertEqual(len(demux_only), 1)
        self.assertEqual(demux_only[0].aliases, ("webm",))

    def test_device_lines_are_not_formats(self):
        entries = parse_formats(FORMATS_SAMPLE)
        self.assertNotIn("d", {entry.name for entry in entries})
        devices = [entry for entry in entries if entry.device]
        self.assertEqual([entry.name for entry in devices], ["lavfi"])
        self.assertEqual(devices[0].description, "Libavfilter virtual input device")

    def test_legend_lines_are_skipped(self):
        names = {entry.name for entry in parse_formats(FORMATS_SAMPLE)}
        for legend in ("D.", ".E.", "..d", "---"):
            self.assertNotIn(legend, names)

    def test_codec_kinds_and_experimental(self):
        entries = {entry.name: entry for entry in parse_codecs(DECODERS_SAMPLE)}
        self.assertEqual(entries["aac"].kind, "audio")
        self.assertEqual(entries["012v"].kind, "video")
        self.assertEqual(entries["subrip"].kind, "subtitle")
        self.assertTrue(entries["vorbis"].experimental)
        self.assertFalse(entries["aac"].experimental)

    def test_an_encoder_knows_the_codec_it_produces(self):
        # "(codec x)" is printed only when the encoder is not named after its
        # codec; the rest are their own codec.
        entries = {entry.name: entry for entry in parse_codecs(
            """Encoders:
 V..... = Video
 A..... = Audio
 ------
 A....D libmp3lame          libmp3lame MP3 (MPEG audio layer 3) (codec mp3)
 A....D aac                  AAC (Advanced Audio Coding)
"""
        )}
        self.assertEqual(entries["libmp3lame"].codec_name, "mp3")
        self.assertEqual(entries["aac"].codec_name, "aac")

    def test_muxer_help_extensions_and_defaults(self):
        info = parse_format_help(MUXER_HELP)
        self.assertEqual(info["extensions"], "mkv")
        self.assertEqual(info["video"], "h264")
        self.assertEqual(info["audio"], "vorbis")
        self.assertEqual(info["subtitle"], "ass")

    def test_multiple_extensions_are_split(self):
        info = parse_format_help("    Common extensions: ogg,oga,ogv,opus.\n")
        self.assertEqual(info["extensions"], "ogg,oga,ogv,opus")


LIVE_CATALOGS: dict[str, Catalog] = {}


def live_catalog(binaries: Binaries | None = None) -> Catalog:
    """The live ffmpeg's catalog, built once per test process.

    A build is one ffmpeg process per muxer and one per demuxer: 556 of them for
    the build this table ships with, which is about two minutes on windows-latest
    and three seconds on Linux, because what costs is process creation. Every
    class that needs a catalog needs the same one, so the build is shared rather
    than repeated - thirteen builds used to be four fifths of the suite's wall
    time, and each of them re-proved the same fact.

    The cache holds the LIVE build, never data/capability.json. A class whose
    behaviour depends on a capability this ffmpeg has and the shipped table lacks
    must still see the live answer; the shipped table is compared with the live
    build in ShippedTableTests, where that comparison can fail, and it is not
    substituted for the build anywhere.
    """

    binaries = binaries or locate()
    key = str(binaries.ffmpeg)
    if key not in LIVE_CATALOGS:
        LIVE_CATALOGS[key] = build_catalog(binaries)
    return LIVE_CATALOGS[key]


class CatalogTests(unittest.TestCase):
    def test_extension_maps(self):
        catalog = fake_catalog()
        self.assertEqual(catalog.muxers_for(".WAV"), ["wav"])
        self.assertEqual(catalog.demuxers_for("wav"), ["wav"])
        self.assertEqual(catalog.muxers_for("xyz"), [])
        self.assertFalse(catalog.can_write_extension("xyz"))

    def test_counts(self):
        counts = fake_catalog().counts()
        self.assertEqual(counts["muxers"], 3)
        self.assertEqual(counts["audio_encoders"], 3)

    def test_encoder_prefers_muxer_default(self):
        choice = fake_catalog().pick_encoder("flac", "audio")
        self.assertEqual(choice.name, "flac")
        self.assertEqual(choice.source, "muxer-default")

    def test_declared_codec_is_tried_even_when_the_encoder_name_differs(self):
        # `-c:a adpcm_g726` resolves to the g726 encoder, so a muxer that names
        # a codec rather than an encoder is still usable.
        catalog = fake_catalog(encoders=("libmp3lame",))
        choice = catalog.pick_encoder("flac", "audio")
        self.assertEqual(choice.name, "flac")
        self.assertEqual(choice.source, "muxer-default")

    def test_encoder_falls_back_when_the_muxer_declares_nothing(self):
        catalog = fake_catalog_with(muxer_info={"wav": {"extensions": "wav"}},
                                    encoders=("libmp3lame",))
        choice = catalog.pick_encoder("wav", "audio")
        self.assertEqual(choice.name, "libmp3lame")
        self.assertEqual(choice.source, "preference")

    def test_candidates_keep_a_declared_codec_that_is_not_an_encoder_name(self):
        catalog = fake_catalog_with(
            muxer_info={"wav": {"extensions": "wav", "audio": "adpcm_g726"}},
            encoders=("libmp3lame",),
        )
        names = [choice.name for choice in catalog.encoder_candidates("wav", "audio")]
        self.assertEqual(names[0], "adpcm_g726")

    def test_candidates_put_declared_first(self):
        catalog = fake_catalog(encoders=("libmp3lame", "flac"))
        names = [choice.name for choice in catalog.encoder_candidates("flac", "audio")]
        self.assertEqual(names[0], "flac")
        self.assertIn("libmp3lame", names)

    def test_read_extensions_include_the_muxer_help_union(self):
        # The wav and mpegts demuxers declare no common extensions of their
        # own; their extensions come from the matching muxer's help. Dropping
        # that union silently shrinks the readable set.
        catalog = live_catalog()
        self.assertTrue(catalog.demuxers_for("wav"))
        self.assertTrue(catalog.demuxers_for("ts"))
        self.assertIn("wav", catalog.demuxers_for("wav"))

    def test_saved_catalog_round_trip(self):
        catalog = live_catalog()
        payload = json.loads(json.dumps(catalog.to_dict()))
        restored = catalog_from_dict(payload, locate())
        self.assertEqual(restored.counts(), catalog.counts())
        self.assertEqual(restored.muxers_for("mkv"), catalog.muxers_for("mkv"))
        self.assertEqual(restored.demuxers_for("mp4"), catalog.demuxers_for("mp4"))

    def test_a_hardware_encoder_listed_first_does_not_win(self):
        """A row must not fail because the build lists a device encoder first."""

        catalog = fake_catalog_with(
            formats=(FormatEntry(("mp4",), demux=True, mux=True),),
            muxer_info={"mp4": {"extensions": "mp4", "video": "h264"}},
            encoders=(
                CodecEntry("h264_amf", "video", False, "", "h264"),
                CodecEntry("h264_qsv", "video", False, "", "h264"),
                CodecEntry("libx264", "video", False, "", "h264"),
            ),
        )
        self.assertEqual(catalog.resolve_encoder_name("video", "h264"), "libx264")

    def test_a_hardware_encoder_is_still_the_answer_when_it_is_all_there_is(self):
        catalog = fake_catalog_with(
            formats=(FormatEntry(("mp4",), demux=True, mux=True),),
            muxer_info={"mp4": {"extensions": "mp4", "video": "h264"}},
            encoders=(CodecEntry("h264_qsv", "video", False, "", "h264"),),
        )
        self.assertEqual(catalog.resolve_encoder_name("video", "h264"), "h264_qsv")

    def test_a_codec_name_resolves_to_the_encoder_that_produces_it(self):
        catalog = fake_catalog_with(
            formats=(FormatEntry(("amr",), demux=True, mux=True),),
            muxer_info={"amr": {"extensions": "amr", "audio": "amr_nb"}},
            encoders=(
                CodecEntry("libopencore_amrnb", "audio", False, "", "amr_nb"),
                CodecEntry("aac", "audio", False, ""),
            ),
        )
        # The declared codec name is not an encoder name on this build, and
        # `-c:a amr_nb` still encodes: the encoder is what the row records.
        self.assertEqual(
            catalog.resolve_encoder_name("audio", "amr_nb"), "libopencore_amrnb"
        )
        self.assertEqual(catalog.resolve_encoder_name("audio", "aac"), "aac")
        self.assertEqual(catalog.resolve_encoder_name("audio", "unknown"), "unknown")

    def test_the_saved_table_resolves_encoders_the_way_the_live_build_does(self):
        catalog = live_catalog()
        restored = catalog_from_dict(json.loads(json.dumps(catalog.to_dict())), locate())
        for kind, codec in (("video", "h264"), ("video", "webp"), ("video", "vp8"),
                            ("video", "flv1"), ("audio", "mp3"), ("audio", "dts")):
            self.assertEqual(
                restored.resolve_encoder_name(kind, codec),
                catalog.resolve_encoder_name(kind, codec),
                f"{kind}/{codec}",
            )


CAPABILITY_TABLE = os.path.join(os.path.dirname(PACKAGE_DIR), "data", "capability.json")


def pack_check_module():
    """tools/pack_check.py, imported without running it or reading this argv.

    The pack gate already compares the committed capability table with a freshly
    generated one, and the same function decides what counts as a difference
    here. Two comparisons that disagreed about that would let a table through one
    gate and stop it at the other.
    """

    import importlib.util

    path = os.path.join(os.path.dirname(PACKAGE_DIR), "tools", "pack_check.py")
    spec = importlib.util.spec_from_file_location("pack_check_for_tests", path)
    module = importlib.util.module_from_spec(spec)
    saved, sys.argv = sys.argv, [sys.argv[0]]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = saved
    return module


class ShippedTableTests(unittest.TestCase):
    """The live ffmpeg against the table the engine ships, once and by name.

    Thirteen classes used to build their own catalog, and none of them compared
    that answer with data/capability.json. The build is shared now, so this is the
    one place the comparison happens - and it can fail. A runner whose ffmpeg
    disagrees with the shipped table is the failure this suite exists to find, and
    here it is said once, with the first difference printed, instead of being
    spread thinly across thirteen builds that each re-proved the live answer
    without ever looking at the shipped one.
    """

    def test_the_live_ffmpeg_agrees_with_the_shipped_capability_table(self):
        with open(CAPABILITY_TABLE, encoding="utf-8") as handle:
            shipped = json.load(handle)
        live = live_catalog().to_dict()
        described = shipped["build"]
        # Two different facts can fail this test, and they must not read alike. On
        # a machine whose ffmpeg is not the build the table describes, the table
        # was not checked at all - that is a fact about the machine. On the runner,
        # where the workflow installs the build the table describes, a difference
        # can only be the table being wrong about a build it claims to describe,
        # which is the defect this test exists to find. A skip would say neither.
        if (live["build"]["version"], live["build"]["configuration"]) != (
                described["version"], described["configuration"]):
            self.fail(
                "this machine's ffmpeg is not the build data/capability.json "
                "describes, so the shipped table was NOT checked here. This ffmpeg "
                f"is {live['build']['version']}; the table describes "
                f"{described['version']}. Nothing in this failure says the table is "
                "wrong: run it where that build is installed - the formats-suite job "
                "installs it - to check the table itself.")
        # The build block is compared above by version and configuration only: the
        # binary's own file name and directory are properties of this machine, not
        # of the build, and a table is not wrong because a runner found ffmpeg.exe
        # where the builder found ffmpeg.EXE.
        check = pack_check_module()
        left = {key: value for key, value in check.strip(shipped).items()
                if key != "build"}
        right = {key: value for key, value in check.strip(live).items()
                 if key != "build"}
        difference = check.first_difference(left, right, "capability")
        self.assertIsNone(
            difference,
            "data/capability.json is wrong about a build it claims to describe: "
            f"this ffmpeg IS {described['version']}, and the document disagrees at "
            f"{difference}. This is the defect this test exists to find.",
        )


def audit_row(muxer, intent, status=VERIFIED, codecs=None, params=None, detail=""):
    return {
        "muxer": muxer,
        "intent": intent,
        "status": status,
        "codecs": codecs or {"audio": "flac"},
        "params": params or {},
        "detail": detail,
    }


class PlanTests(unittest.TestCase):
    """A plan is built from a measured row, or refused. It is not re-derived."""

    def test_plan_takes_codecs_and_parameters_from_the_row(self):
        audit = audit_index([audit_row(
            "flac", "audio",
            codecs={"audio": "flac"},
            params={"audio_codec": "flac", "audio_opts": ["-ar", "44100"]},
        )])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit)
        self.assertTrue(plan.ok, plan.detail)
        self.assertTrue(plan.measured)
        self.assertIn("flac", plan.argv)
        self.assertIn("-ar", plan.argv)

    def test_plan_refuses_without_an_audit(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac")
        self.assertFalse(plan.ok)
        self.assertEqual(plan.refusal, "no_measurement")

    def test_plan_refuses_when_the_pair_was_never_measured(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit_index([]))
        self.assertEqual(plan.refusal, "no_measurement")
        self.assertIn("never measured", plan.detail)

    def test_plan_refuses_when_the_audit_failed(self):
        audit = audit_index([audit_row("flac", "audio", status=FAILED,
                                       detail="the muxer refused")])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit)
        self.assertEqual(plan.refusal, "audit_failed")
        self.assertIn("the muxer refused", plan.detail)

    def test_plan_refuses_a_written_but_unreadable_row(self):
        audit = audit_index([audit_row("flac", "audio", status=WRITTEN_UNREADABLE,
                                       detail="does not probe")])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit)
        self.assertEqual(plan.refusal, "audit_failed")

    def test_audio_plan_for_a_container_that_needs_video(self):
        audit = audit_index([audit_row(
            "wav", "audio",
            codecs={"audio": "pcm_s16le", "video": "libx264"},
            params={"audio_codec": "pcm_s16le", "video_codec": "libx264"},
        )])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.wav", audit=audit)
        self.assertTrue(plan.ok, plan.detail)
        self.assertIn("0:v:0", plan.argv)

    def test_unmeasured_mode_plans_but_says_so(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", strict=False)
        self.assertTrue(plan.ok, plan.detail)
        self.assertFalse(plan.measured)
        self.assertTrue(any("unmeasured" in warning for warning in plan.warnings))

    def test_unknown_target_is_refused(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.xyz")
        self.assertEqual(plan.refusal, "unknown_target")

    def test_target_without_extension_is_refused(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out")
        self.assertEqual(plan.refusal, "target_without_extension")

    def test_same_path_is_refused(self):
        plan = plan_transcode(fake_catalog(), "a.wav", "a.wav")
        self.assertEqual(plan.refusal, "same_path")

    def test_video_plan_maps_both_streams(self):
        catalog = fake_catalog_with(
            formats=(FormatEntry(("mp4",), demux=True, mux=True),),
            muxer_info={"mp4": {"extensions": "mp4", "video": "libx264",
                                "audio": "aac"}},
            encoders=(CodecEntry("libx264", "video", False, ""),
                      CodecEntry("aac", "audio", False, "")),
        )
        audit = audit_index([audit_row(
            "mp4", "video",
            codecs={"video": "libx264", "audio": "aac"},
            params={"video_codec": "libx264", "video_opts": ["-pix_fmt", "yuv420p"],
                    "audio_codec": "aac", "audio_opts": []},
        )])
        plan = plan_transcode(catalog, "in.mkv", "out.mp4", intent="video", audit=audit)
        self.assertTrue(plan.ok, plan.detail)
        self.assertEqual(plan.video_codec, "libx264")
        self.assertEqual(plan.audio_codec, "aac")
        self.assertIn("0:v:0", plan.argv)
        self.assertIn("0:a:0?", plan.argv)

    def test_audit_rows_are_judged_by_status_not_by_a_missing_key(self):
        audit = audit_index([
            {"muxer": "flac", "intent": "audio", "status": VERIFIED},
            {"muxer": "wav", "intent": "audio", "status": WRITTEN_UNREADABLE},
        ])
        self.assertTrue(audit[("flac", "audio")]["ok"])
        self.assertFalse(audit[("wav", "audio")]["ok"])


class AuditGateTests(unittest.TestCase):
    """The gates inside the audit, tested without depending on one build."""

    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-gate-")

    def _good_wav(self) -> str:
        path = os.path.join(self.tmp, "good.wav")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", path],
            check=True,
        )
        return path

    def test_a_file_that_does_not_decode_is_not_verified(self):
        path = self._good_wav()
        with mock.patch("formats_engine.audit._decodes", return_value=False):
            ok, _, detail, _ = _verify(
                self.binaries, path, "wav", "audio", 20,
                allowed_formats={"wav"}, expected_formats={"wav"},
            )
        self.assertFalse(ok)
        self.assertIn("does not decode", detail)

    def test_a_written_file_that_fails_verification_is_not_verified(self):
        # If the read-back fails after the muxer wrote something, the row must
        # be written_unreadable, never verified.
        with mock.patch(
            "formats_engine.audit._verify",
            return_value=(False, "probed", "written file does not decode", []),
        ):
            results = run_audit(self.catalog, self.tmp, intents=("audio",), only="wav")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, WRITTEN_UNREADABLE)
        self.assertGreater(results[0].output_bytes, 0)

    def test_exclusions_all_name_real_muxers(self):
        self.assertEqual(stale_exclusions(self.catalog), [])


class ArtifactTests(unittest.TestCase):
    """An artifact must read back the same through the path that consumes it."""

    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-artifacts-")

    def test_a_merged_audit_keeps_every_field_plan_needs(self):
        rows = run_audit(self.catalog, os.path.join(self.tmp, "w"),
                         intents=("audio",), only="flac")
        rows += run_audit(self.catalog, os.path.join(self.tmp, "w"),
                          intents=("audio",), only="wav")
        self.assertEqual(len(rows), 2)
        shard_a = os.path.join(self.tmp, "a.json")
        shard_b = os.path.join(self.tmp, "b.json")
        write_results(shard_a, self.catalog, rows[:1])
        write_results(shard_b, self.catalog, rows[1:])
        merged = merge_audits([shard_a, shard_b])
        stored = {(item["muxer"], item["intent"]): item for item in merged["results"]}
        for original in rows:
            written = original.as_dict()
            back = stored[(original.muxer, original.intent)]
            for field in ("status", "codecs", "params", "identified",
                          "declared", "output_bytes", "extension", "readback",
                          "measured_by", "measured_on"):
                self.assertEqual(back[field], written[field],
                                 f"{original.muxer}/{field} changed on the way through")
        plan = plan_transcode(
            self.catalog, "in.mp3", os.path.join(self.tmp, "x.flac"),
            audit=audit_index(merged["results"]),
        )
        self.assertTrue(plan.ok, plan.detail)

    def test_a_merged_table_takes_the_latest_stamp_it_was_given(self):
        rows = run_audit(self.catalog, os.path.join(self.tmp, "w3"),
                         intents=("audio",), only="flac")
        shard_a = os.path.join(self.tmp, "e.json")
        shard_b = os.path.join(self.tmp, "f.json")
        write_results(shard_a, self.catalog, rows)
        write_results(shard_b, self.catalog, rows)
        for path, stamp in ((shard_a, "2026-01-01T00:00:00+00:00"),
                            (shard_b, "2026-03-01T00:00:00+00:00")):
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            payload["recorded_at"] = stamp
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
        merged = merge_audits([shard_a, shard_b])
        self.assertEqual(merged["recorded_at"], "2026-03-01T00:00:00+00:00")

    def test_a_merged_audit_refuses_parts_from_different_builds(self):
        rows = run_audit(self.catalog, os.path.join(self.tmp, "w2"),
                         intents=("audio",), only="flac")
        shard_a = os.path.join(self.tmp, "c.json")
        shard_b = os.path.join(self.tmp, "d.json")
        write_results(shard_a, self.catalog, rows)
        write_results(shard_b, self.catalog, rows)
        with open(shard_b, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["build"]["identity"] = "0000000000000000"
        with open(shard_b, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        with self.assertRaises(ValueError) as caught:
            merge_audits([shard_a, shard_b])
        self.assertIn("re-measure the shards together", str(caught.exception))

    def test_the_table_uses_a_software_encoder_where_this_build_has_one(self):
        """A row must not be proven with a device encoder when software exists.

        Checked on the shipped table, so a build that lists h264_amf or
        h264_qsv before libx264 - a Windows build can - shows up here as a
        recorded device encoder rather than as unexplained failures.
        """

        path = os.path.join(os.path.dirname(PACKAGE_DIR), "data", "audit.json")
        if not os.path.exists(path):
            self.skipTest("no shipped table to check")
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
        encoders = list(self.catalog.inventory.encoders)
        by_name = {entry.name: entry for entry in encoders}
        checked = 0
        for row in payload.get("results", []):
            if row["status"] != VERIFIED:
                continue
            for kind in ("video", "audio", "subtitle"):
                recorded = ((row.get("params") or {}).get(f"{kind}_codec")
                            or (row.get("codecs") or {}).get(kind))
                if not recorded:
                    continue
                entry = by_name.get(recorded)
                codec = entry.codec_name if entry is not None else recorded
                software = [
                    item.name for item in encoders
                    if item.kind == kind and item.codec_name == codec
                    and not is_hardware_encoder(item.name)
                ]
                if not software:
                    continue
                checked += 1
                self.assertFalse(
                    is_hardware_encoder(recorded),
                    f"{row['muxer']}/{row['intent']} recorded {recorded!r} "
                    f"where {software[0]!r} is available on this build",
                )
        self.assertGreater(checked, 100, "the check did not run over the table")

    def test_a_headerless_row_is_marked_and_counted(self):
        # f32le has no header, so the read-back has to name the format.
        rows = run_audit(self.catalog, os.path.join(self.tmp, "h"),
                         intents=("audio",), only="f32le")
        self.assertEqual(rows[0].status, VERIFIED)
        self.assertTrue(rows[0].headerless)
        summary = summarise(rows)
        self.assertEqual(summary["headerless_verified"], 1)

    def test_stale_exclusions_are_detected(self):
        with mock.patch.dict(EXCLUDED_MUXERS, {"not_a_real_muxer": "test entry"}):
            self.assertEqual(stale_exclusions(self.catalog), ["not_a_real_muxer"])


class RealMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-test-")

    def _make(self, name, *args):
        path = os.path.join(self.tmp, name)
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             *args, path],
            check=True,
        )
        return path

    def test_audio_file_is_ready(self):
        path = self._make("tone.wav", "-f", "lavfi", "-i",
                          "sine=frequency=440:duration=0.2")
        info = probe_file(path, self.binaries, self.catalog)
        self.assertEqual(info.status, "ready")
        self.assertTrue(info.has_audio)
        self.assertEqual(info.audio_stream.codec_name, "pcm_s16le")

    def test_video_only_file_reports_no_audio(self):
        path = self._make("silent.mp4", "-f", "lavfi", "-i",
                          "testsrc=size=160x120:rate=10:duration=0.2",
                          "-c:v", "libx264", "-pix_fmt", "yuv420p")
        info = probe_file(path, self.binaries, self.catalog)
        self.assertEqual(info.status, "no_audio_stream")
        self.assertFalse(info.has_audio)

    def test_text_file_is_unreadable(self):
        path = os.path.join(self.tmp, "fake.wav")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("this is not audio")
        info = probe_file(path, self.binaries, self.catalog)
        self.assertEqual(info.status, "unreadable")
        self.assertEqual(info.reason, "probe_failed")

    def test_empty_file_is_reported_as_empty(self):
        path = os.path.join(self.tmp, "empty.wav")
        open(path, "wb").close()
        info = probe_file(path, self.binaries, self.catalog)
        self.assertEqual(info.status, "empty_file")

    def test_default_probe_catches_header_only_truncated_mkv(self):
        full = self._make("long.mkv", "-f", "lavfi", "-i",
                          "sine=frequency=440:duration=4", "-c:a", "libmp3lame")
        truncated = os.path.join(self.tmp, "trunc.mkv")
        with open(full, "rb") as handle:
            data = handle.read()
        with open(truncated, "wb") as handle:
            handle.write(data[: int(len(data) * 0.03)])
        info = probe_file(truncated, self.binaries, self.catalog)
        self.assertEqual(info.status, "damaged")
        self.assertEqual(info.reason, "truncated")
        self.assertIn("last audio packet", info.detail)
        with mock.patch.object(probe_module, "_tail_check", side_effect=lambda result, *rest: result):
            deep = probe_file(truncated, self.binaries, self.catalog, deep=True)
        self.assertEqual(deep.status, "damaged")
        self.assertEqual(deep.reason, "truncated")
        self.assertLess(deep.decoded_duration, deep.duration)

    def test_default_probe_respects_audio_stream_duration_tags_in_mkv(self):
        engine = Engine(self.catalog, None)
        for gap in (1, 3, 8):
            path = self._make(
                f"video20-audio-gap{gap}.mkv",
                "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=20",
                "-f", "lavfi", "-i", f"sine=frequency=440:duration={20-gap}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-f", "matroska",
            )
            info = probe_file(path, self.binaries, self.catalog)
            self.assertEqual(info.status, "ready", f"{gap}s gap: {info.detail}")
            self.assertIsNotNone(info.audio_stream.duration)
            self.assertTrue(engine.decide(path)["ok"], f"{gap}s gap")

    def test_deep_probe_accepts_audio_that_ends_before_the_video(self):
        """A fade-out or credit roll is healthy, however far the sound stops short.

        The deep decode measures the audio it produced against the audio
        stream's own duration, not against the container's: an mkv whose
        sound ends 1, 3 or 8 seconds before the picture is whole.
        """

        engine = Engine(self.catalog, None)
        paths = {}
        for gap in (1, 3, 8):
            path = self._make(
                f"deep-gap{gap}.mkv",
                "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=20",
                "-f", "lavfi", "-i", f"sine=frequency=440:duration={20 - gap}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-f", "matroska",
            )
            paths[gap] = path
            shallow = probe_file(path, self.binaries, self.catalog)
            deep = probe_file(path, self.binaries, self.catalog, deep=True)
            self.assertEqual(shallow.status, "ready", f"{gap}s gap: {shallow.detail}")
            self.assertEqual(deep.status, "ready", f"{gap}s gap: {deep.detail}")
            self.assertLess(deep.decoded_duration, deep.duration)
            self.assertTrue(engine.decide(path, deep=True)["ok"], f"{gap}s gap")

        # Mutation check: measuring the decode against the container duration,
        # which is what the deep check did before, calls the same healthy file
        # damaged. The assertions above depend on the audio stream's duration.
        with mock.patch.object(
            probe_module, "_audio_expected_duration", return_value=20.0
        ):
            mutated = probe_file(paths[8], self.binaries, self.catalog, deep=True)
        self.assertEqual(mutated.status, "damaged")
        self.assertEqual(mutated.reason, "truncated")

    def test_default_probe_catches_90_percent_vbr_mp3_cut_and_keeps_healthy_vbr(self):
        full = self._make(
            "healthy-vbr.mp3", "-f", "lavfi", "-i",
            "anoisesrc=color=pink:sample_rate=44100:duration=20",
            "-c:a", "libmp3lame", "-q:a", "4", "-write_xing", "1",
        )
        truncated = os.path.join(self.tmp, "truncated-vbr.mp3")
        with open(full, "rb") as handle:
            data = handle.read()
        with open(truncated, "wb") as handle:
            handle.write(data[: int(len(data) * 0.9)])

        healthy_info = probe_file(full, self.binaries, self.catalog)
        healthy_deep_info = probe_file(full, self.binaries, self.catalog, deep=True)
        damaged_info = probe_file(truncated, self.binaries, self.catalog)
        self.assertEqual(healthy_info.status, "ready", healthy_info.detail)
        self.assertEqual(healthy_deep_info.status, "ready", healthy_deep_info.detail)
        self.assertEqual(damaged_info.status, "damaged", damaged_info.detail)
        self.assertEqual(damaged_info.reason, "truncated")

        # Mutation check: removing the default tail gate lets the same damaged
        # input through, so the passing assertion above depends on this check.
        with mock.patch.object(probe_module, "_tail_check", side_effect=lambda info, *rest: info):
            mutated_info = probe_file(truncated, self.binaries, self.catalog)
        self.assertEqual(mutated_info.status, "ready")

    def test_deep_probe_rejects_no_decoded_audio_with_promised_duration(self):
        info = probe_module.MediaInfo(
            path="header-only.mkv", status="ready", reason="ok",
            streams=(probe_module.Stream(
                index=0, kind="audio", codec_name="mp3", codec_long_name="",
                duration=None,
            ),),
            duration=4.0,
        )
        no_output = subprocess.CompletedProcess([], 0, "out_time_us=0", "")
        with mock.patch.object(probe_module, "run", return_value=no_output):
            deep = probe_module._deep_check(info, self.binaries, timeout=5)
        self.assertEqual(deep.status, "damaged")
        self.assertEqual(deep.reason, "truncated")
        self.assertIsNone(deep.decoded_duration)

    def test_deep_probe_leaves_a_whole_file_ready(self):
        full = self._make("whole.mkv", "-f", "lavfi", "-i",
                          "sine=frequency=440:duration=1", "-c:a", "libmp3lame")
        info = probe_file(full, self.binaries, self.catalog, deep=True)
        self.assertEqual(info.status, "ready")
        self.assertIsNotNone(info.decoded_duration)

    def test_missing_file_is_reported(self):
        info = probe_file(os.path.join(self.tmp, "nope.wav"), self.binaries)
        self.assertEqual(info.reason, "file_not_found")

    def test_plan_matches_a_real_conversion(self):
        source = self._make("tone2.wav", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=0.2")
        info = probe_file(source, self.binaries, self.catalog)
        rows = run_audit(self.catalog, os.path.join(self.tmp, "audit"),
                         intents=("audio",), only="flac")
        plan = plan_transcode(
            self.catalog, source, os.path.join(self.tmp, "o.flac"),
            info=info, audit=audit_index(rows),
        )
        self.assertTrue(plan.ok, plan.detail)
        completed = subprocess.run(plan.argv, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr[-400:])
        back = probe_file(plan.argv[-1], self.binaries, self.catalog)
        self.assertEqual(back.status, "ready")
        self.assertEqual(back.audio_stream.codec_name, "flac")


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.workdir = tempfile.mkdtemp(prefix="formats-engine-audit-")

    def test_known_good_containers_verify(self):
        for muxer in ("wav", "flac", "mp3"):
            results = run_audit(self.catalog, self.workdir, intents=("audio",),
                                only=muxer)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].status, VERIFIED, results[0].detail)
            self.assertGreater(results[0].output_bytes, 0)

    def test_unwritable_container_fails_with_a_reason(self):
        results = run_audit(self.catalog, self.workdir, intents=("video",),
                            only="cavsvideo")
        self.assertEqual(results[0].status, FAILED)
        self.assertTrue(results[0].detail)

    def test_excluded_container_is_marked_excluded(self):
        results = run_audit(self.catalog, self.workdir, intents=("audio",),
                            only="hls")
        self.assertEqual(results[0].status, "excluded")

    def test_summary_counts_every_status(self):
        results = [
            AuditResult("wav", "audio", VERIFIED),
            AuditResult("hls", "audio", "excluded"),
            AuditResult("cavsvideo", "video", FAILED),
            AuditResult("ttml", "subtitle", WRITTEN_UNREADABLE),
        ]
        summary = summarise(results)
        self.assertEqual(summary["checks"], 4)
        self.assertEqual(summary["by_status"][VERIFIED], 1)
        self.assertEqual(summary["containers_verified"], 1)
        # a container that was only written-but-unreadable still counts as tried
        self.assertEqual(summary["containers_attempted"], 3)
        self.assertEqual(summary["containers_written_unreadable_only"], 1)


class VerificationTests(unittest.TestCase):
    """The read-back rule itself: a file that does not read back is a failure."""

    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-verify-")

    def test_a_video_only_file_fails_the_audio_check(self):
        path = os.path.join(self.tmp, "video-only.mp4")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=0.2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", path],
            check=True,
        )
        ok, _, detail, _ = _verify(self.binaries, path, "mp4", "audio", 20)
        self.assertFalse(ok)
        self.assertIn("streams", detail)

    def test_a_truncated_file_fails_the_read_back(self):
        path = os.path.join(self.tmp, "truncated.wav")
        with open(path, "wb") as handle:
            handle.write(b"RIFF0000WAVE")
        ok, _, detail, _ = _verify(self.binaries, path, "wav", "audio", 20)
        self.assertFalse(ok)
        self.assertTrue(detail)

    def test_a_real_audio_file_passes(self):
        path = os.path.join(self.tmp, "good.wav")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", path],
            check=True,
        )
        ok, readback, detail, identified = _verify(
            self.binaries, path, "wav", "audio", 20,
            allowed_formats={"wav"}, expected_formats={"wav"},
        )
        self.assertTrue(ok, detail)
        self.assertIn("decoded", readback)
        self.assertIn("wav", identified)

    def test_a_file_of_the_wrong_container_is_rejected(self):
        # The reviewer's case: a real mp4 offered as a flac, and an mp3 as a wav.
        mp4 = os.path.join(self.tmp, "real.mp4")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=0.2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", mp4],
            check=True,
        )
        ok, _, detail, _ = _verify(
            self.binaries, mp4, "flac", "audio", 20,
            allowed_formats={"flac"}, expected_formats={"flac"},
        )
        self.assertFalse(ok)
        self.assertIn("identifies as", detail)

        mp3 = os.path.join(self.tmp, "real.mp3")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", mp3],
            check=True,
        )
        ok, _, detail, _ = _verify(
            self.binaries, mp3, "wav", "audio", 20,
            allowed_formats={"wav"}, expected_formats={"wav"},
        )
        self.assertFalse(ok)
        self.assertIn("identifies as", detail)

    def test_a_headerless_file_is_marked_headerless(self):
        path = os.path.join(self.tmp, "raw.s16le")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2",
             "-c:a", "pcm_s16le", "-f", "s16le", path],
            check=True,
        )
        ok, readback, detail, _ = _verify(
            self.binaries, path, "s16le", "audio", 20,
            allowed_formats={"s16le"}, expected_formats=set(),
        )
        self.assertTrue(ok, detail)
        self.assertIn("hint", readback)

    def test_decodes_rejects_a_broken_file(self):
        path = os.path.join(self.tmp, "broken.wav")
        with open(path, "wb") as handle:
            handle.write(b"not audio at all")
        self.assertFalse(_decodes(self.binaries, path, "wav", 20))


class ApiTests(unittest.TestCase):
    """The single entry point the application calls."""

    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-api-")
        cls.capability = os.path.join(cls.tmp, "capability.json")
        with open(cls.capability, "w", encoding="utf-8") as handle:
            json.dump(cls.catalog.to_dict(), handle)
        rows = []
        for muxer in ("flac", "wav", "mp3", "matroska", "mp4"):
            rows += run_audit(cls.catalog, os.path.join(cls.tmp, "audit"),
                              intents=("audio", "video"), only=muxer)
        cls.audit = os.path.join(cls.tmp, "audit.json")
        write_results(cls.audit, cls.catalog, rows)
        cls.engine = load_engine(cls.capability, cls.audit)

    def _make(self, name, *args):
        path = os.path.join(self.tmp, name)
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             *args, path], check=True,
        )
        return path

    def test_a_decision_has_the_documented_shape(self):
        source = self._make("api.wav", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=0.2")
        decision = self.engine.decide(source, os.path.join(self.tmp, "api.flac"))
        self.assertEqual(decision["schema"], DECISION_SCHEMA)
        for key in ("ok", "intent", "input", "target", "command", "codecs",
                    "refusal", "detail", "warnings", "measured", "engine"):
            self.assertIn(key, decision)
        self.assertTrue(decision["ok"], decision["detail"])
        self.assertTrue(decision["measured"])
        self.assertEqual(decision["command"][0], self.binaries.ffmpeg)
        self.assertTrue(decision["input"]["usable"])

    def test_the_command_it_returns_runs(self):
        source = self._make("api2.wav", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=0.2")
        target = os.path.join(self.tmp, "api2.flac")
        decision = self.engine.decide(source, target)
        self.assertTrue(decision["ok"], decision["detail"])
        completed = subprocess.run(decision["command"], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr[-300:])
        self.assertGreater(os.path.getsize(target), 0)

    def test_an_impossible_target_is_a_refusal_not_an_exception(self):
        source = self._make("api3.wav", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=0.2")
        decision = self.engine.decide(source, os.path.join(self.tmp, "x.zzz"))
        self.assertFalse(decision["ok"])
        self.assertEqual(decision["refusal"], "unknown_target")
        self.assertIsNone(decision["command"])

    def test_a_missing_file_is_a_refusal(self):
        decision = self.engine.decide(os.path.join(self.tmp, "nope.wav"))
        self.assertFalse(decision["ok"])
        self.assertEqual(decision["refusal"], "file_not_found")
        self.assertFalse(decision["input"]["usable"])

    def test_a_subtitle_file_can_be_taken(self):
        path = os.path.join(self.tmp, "api.srt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:00,300\nhi\n")
        decision = self.engine.decide(path)
        self.assertTrue(decision["ok"], decision["detail"])
        self.assertEqual(decision["input"]["streams"]["subtitle"]["codec"], "subrip")

    def test_a_video_only_file_cannot_give_audio(self):
        path = self._make("api.mp4", "-f", "lavfi", "-i",
                          "testsrc=size=160x120:rate=10:duration=0.2",
                          "-c:v", "libx264", "-pix_fmt", "yuv420p")
        decision = self.engine.decide(path, os.path.join(self.tmp, "api.m4a"))
        self.assertFalse(decision["ok"])
        self.assertEqual(decision["refusal"], "input_no_audio")

    def test_intent_is_inferred_from_a_subtitle_target(self):
        source = self._make("api4.wav", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=0.2")
        decision = self.engine.decide(source, os.path.join(self.tmp, "x.srt"))
        self.assertEqual(decision["intent"], "subtitle")

    def test_every_decision_that_says_ok_produces_a_file(self):
        # The surface the application uses, end to end: if decide says ok, the
        # command it returns must actually write the target.
        audio = self._make("sweep.wav", "-f", "lavfi", "-i",
                           "sine=frequency=440:duration=0.3")
        video = self._make("sweep.mp4", "-f", "lavfi", "-i",
                           "testsrc=size=160x120:rate=10:duration=0.3",
                           "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
                           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                           "-shortest")
        targets = [
            (audio, "flac", "audio"), (audio, "wav", "audio"),
            (audio, "mp3", "audio"), (audio, "mkv", "audio"),
            (video, "mp4", "video"), (video, "mkv", "video"),
        ]
        answered_ok = 0
        for source, extension, intent in targets:
            target = os.path.join(self.tmp, f"sweep-out.{extension}")
            decision = self.engine.decide(source, target, intent=intent)
            if not decision["ok"]:
                continue
            answered_ok += 1
            completed = subprocess.run(decision["command"], capture_output=True,
                                       text=True)
            self.assertEqual(completed.returncode, 0,
                             f"{extension}/{intent}: {completed.stderr[-200:]}")
            self.assertGreater(os.path.getsize(target), 0)
        self.assertGreaterEqual(answered_ok, 4)

    def test_a_missing_table_is_an_explicit_error(self):
        with self.assertRaises(EngineUnavailable):
            Engine.load(os.path.join(self.tmp, "absent.json"), self.audit)


class VideoRowAudioTests(unittest.TestCase):
    """A video row proven with `-an` plans a conversion that drops the sound.

    The audit asks for every video row with sound first, and walks the audio
    encoder candidates, because the codec a muxer declares is a codec name
    and not always an encoder name in this build (matroska declares `vorbis`;
    the encoder is `libvorbis`). A container that can hold both streams must
    be proven with both, or `decide` answers ok and writes one stream.
    """

    # Containers that carry video and sound. Each was proven with `-an` before
    # the video mode walked the audio encoder candidates.
    CARRIES_AUDIO = ("matroska", "nut", "ogg", "ogv", "3gp", "3g2")

    @classmethod
    def setUpClass(cls):
        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-video-audio-")
        cls.workdir = os.path.join(cls.tmp, "audit")
        cls.source = os.path.join(cls.tmp, "av.mp4")
        subprocess.run(
            [cls.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-f", "mp4", cls.source],
            check=True,
        )
        cls.rows = []
        for muxer in cls.CARRIES_AUDIO:
            cls.rows += run_audit(cls.catalog, cls.workdir, intents=("video",),
                                  only=muxer)
        cls.audit = audit_index(cls.rows)

    def _row(self, muxer):
        return next(row for row in self.rows if row.muxer == muxer)

    def test_every_container_that_can_hold_sound_is_proven_with_it(self):
        for muxer in self.CARRIES_AUDIO:
            with self.subTest(muxer=muxer):
                row = self._row(muxer)
                self.assertEqual(row.status, VERIFIED, row.detail)
                audio = (row.params or {}).get("audio_codec")
                self.assertTrue(audio, f"{muxer} was proven without audio")
                self.assertTrue(self.catalog.encoder_available(audio, "audio"))

    def test_a_video_conversion_writes_both_streams(self):
        for muxer in self.CARRIES_AUDIO:
            with self.subTest(muxer=muxer):
                row = self._row(muxer)
                target = os.path.join(self.tmp, f"out-{muxer}.{row.extension}")
                engine = Engine(self.catalog, self.audit)
                decision = engine.decide(self.source, target, intent="video")
                self.assertTrue(decision["ok"], decision["detail"])
                self.assertTrue(decision["measured"])
                self.assertIsNotNone(decision["codecs"]["audio"],
                                     decision["detail"])
                self.assertNotIn("-an", decision["command"])
                completed = subprocess.run(decision["command"],
                                           capture_output=True, text=True)
                self.assertEqual(completed.returncode, 0, completed.stderr[-300:])
                back = probe_file(target, self.binaries, self.catalog)
                self.assertTrue(back.has_audio,
                                f"{muxer}: the written file carries no audio")
                self.assertTrue(
                    any(stream.kind == "video" for stream in back.streams),
                    f"{muxer}: the written file carries no video",
                )

    def test_a_row_records_the_encoder_that_ran_not_the_declared_codec(self):
        """A codec name is not always an encoder name, and the row says which ran.

        The mp3 muxer declares the codec `mp3` and matroska declares the video
        codec `h264`; neither is an encoder name on this build, and both encode
        through libmp3lame and libx264. On the Windows build the same is true
        of `amr_nb`, which is encoded by libopencore_amrnb: a row that recorded
        the declared name would carry a name the build has no encoder for.
        """

        for muxer, intent, kind in (("mp3", "audio", "audio"),
                                    ("matroska", "video", "video")):
            with self.subTest(muxer=muxer, kind=kind):
                row = run_audit(self.catalog, os.path.join(self.tmp, "named"),
                                intents=(intent,), only=muxer)[0]
                declared = self.catalog.muxer_defaults(muxer).get(kind)
                resolved = self.catalog.resolve_encoder_name(kind, declared)
                recorded = ((row.params or {}).get(f"{kind}_codec")
                            or (row.codecs or {}).get(kind))
                self.assertEqual(row.status, VERIFIED, row.detail)
                self.assertEqual(recorded, resolved)
                self.assertTrue(
                    self.catalog.encoder_available(recorded, kind),
                    f"{muxer} recorded {recorded!r}, which is not an encoder on "
                    "this build",
                )
                if not self.catalog.encoder_available(declared, kind):
                    self.assertNotEqual(recorded, declared)

    def test_the_run_itself_names_the_encoder_when_the_listing_does_not(self):
        """The log is the fallback when the build prints no `(codec x)` suffix.

        Disabling the listing-based resolution leaves the mp3 row trying the
        declared codec name `mp3`, exactly as a build without the suffix would;
        the run's own log still names libmp3lame, so the row records it.
        """

        with mock.patch.object(Catalog, "resolve_encoder_name",
                               new=lambda *args: args[-1]):
            row = run_audit(self.catalog, os.path.join(self.tmp, "nosuffix"),
                            intents=("audio",), only="mp3")[0]
        self.assertEqual(row.status, VERIFIED, row.detail)
        recorded = (row.params or {}).get("audio_codec")
        self.assertTrue(self.catalog.encoder_available(recorded, "audio"),
                        f"the row recorded {recorded!r}, which is not an encoder")
        self.assertEqual(recorded, self.catalog.resolve_encoder_name("audio", "mp3"))

    def test_the_log_line_names_the_encoder_that_ran(self):
        log = (
            "  Stream #1:0 -> #0:1 (pcm_s16le (native) -> amr_nb (libopencore_amrnb))\n"
            "  Stream #0:0 -> #0:0 (wrapped_avframe (native) -> h264 (libx264))\n"
        )
        self.assertEqual(_encoder_from_log(log, "amr_nb"), "libopencore_amrnb")
        self.assertEqual(_encoder_from_log(log, "h264"), "libx264")
        self.assertIsNone(_encoder_from_log(log, "mp3"))
        self.assertIsNone(_encoder_from_log("", "amr_nb"))
        self.assertIsNone(_encoder_from_log("Conversion failed!", "amr_nb"))

    def test_the_log_does_not_offer_native_as_an_encoder(self):
        # FFmpeg prints `native` in place of the encoder's name when the encoder
        # is the codec's own and is named after the codec: that is not an
        # encoder name, so nothing is recorded from it.
        log = (
            "  Stream #0:0 -> #0:0 (pcm_s16le (native) -> aac (native))\n"
            "  Stream #0:0 -> #0:0 (pcm_s16le (native) -> vorbis (native))\n"
        )
        self.assertIsNone(_encoder_from_log(log, "aac"))
        self.assertIsNone(_encoder_from_log(log, "vorbis"))
        self.assertIsNone(_encoder_from_log(log, "pcm_s16le"))

    def test_the_row_would_lose_its_audio_with_only_the_declared_codec(self):
        """Mutation check: the fix is the candidate walk, not a wider default."""

        real = self.catalog.encoder_candidates

        def declared_only(muxer, intent, limit=3):
            if intent != "audio":
                return real(muxer, intent, limit=limit)
            declared = self.catalog.muxer_defaults(muxer).get("audio")
            return [CodecChoice(declared, "audio", "muxer-default")] if declared else []

        with mock.patch.object(self.catalog, "encoder_candidates",
                               side_effect=declared_only):
            rows = run_audit(self.catalog, os.path.join(self.tmp, "mutated"),
                             intents=("video",), only="matroska")
        row = rows[0]
        self.assertEqual(row.status, VERIFIED, row.detail)
        self.assertIsNone((row.params or {}).get("audio_codec"),
                          "the declared codec alone proved the row with audio")


STATE_DIR = tempfile.mkdtemp(prefix="formats-engine-state-")


def load_engine(*args, **kwargs):
    """Load through the state directory, the way the app does."""

    if not args:
        kwargs.setdefault("state_dir", STATE_DIR)
    return Engine.load(*args, **kwargs)


class ContractTests(unittest.TestCase):
    """The response shape and the reason vocabulary are frozen here."""

    TOP_LEVEL = {"schema", "ok", "intent", "input", "target", "command",
                 "codecs", "refusal", "detail", "warnings", "measured", "engine"}
    INPUT = {"path", "usable", "status", "reason", "container", "duration",
             "decoded_duration", "size_bytes", "detail", "streams"}
    STREAM_KINDS = {"audio", "video", "subtitle"}
    AUDIO = {"codec", "channels", "sample_rate", "language"}
    VIDEO = {"codec", "width", "height"}
    SUBTITLE = {"codec", "language"}
    TARGET = {"path", "extension", "containers"}
    CODECS = {"video", "audio", "subtitle"}
    ENGINE = {"build", "capability_generated_at", "audit_generated_at"}
    REASONS = {
        "ok", "file_not_found", "empty_file", "probe_failed", "probe_json_invalid",
        "no_streams", "no_audio_stream", "no_video_stream", "no_subtitle_stream",
        "video_decode_failed", "tail_unverified", "undecodable_audio_codec",
        "truncated",
        "decode_failed", "unknown_target", "no_measurement", "audit_failed",
        "no_encoder", "input_no_audio", "input_no_video", "input_no_subtitle",
        "container_needs_video", "same_path", "target_without_extension",
        "input_unreadable",
    }

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()

    def test_the_response_keys_are_frozen(self):
        decision = self.engine.decide("/nonexistent/file.wav")
        self.assertEqual(set(decision), self.TOP_LEVEL)
        self.assertEqual(set(decision["input"]), self.INPUT)
        self.assertEqual(set(decision["input"]["streams"]), self.STREAM_KINDS)
        self.assertEqual(set(decision["target"]), self.TARGET)
        self.assertEqual(set(decision["codecs"]), self.CODECS)
        self.assertEqual(set(decision["engine"]), self.ENGINE)

    def test_the_stream_keys_are_frozen(self):
        wav = os.path.join(tempfile.mkdtemp(), "s.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", wav],
                       check=True)
        decision = self.engine.decide(wav)
        self.assertEqual(set(decision["input"]["streams"]["audio"]), self.AUDIO)

    def test_every_documented_reason_code_is_in_the_table(self):
        documented = documented_reason_codes()
        used = source_reason_codes()
        self.assertEqual(
            used, documented,
            "a reason code was added, removed or renamed without updating the table",
        )
        self.assertEqual(used, self.REASONS,
                         "the reason vocabulary changed without being recorded here")

    def test_a_renamed_reason_code_fails_this_contract(self):
        """Mutation check: the table is compared with the code, not with itself."""

        original = sorted(source_reason_codes())[0]
        renamed_code = f"{original}_renamed"
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, "formats_engine")
            shutil.copytree(PACKAGE_DIR, copy)
            for name in sorted(os.listdir(copy)):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(copy, name)
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text.replace(f'"{original}"', f'"{renamed_code}"'))
            renamed = source_reason_codes(copy)
        self.assertIn(renamed_code, renamed)
        self.assertNotIn(original, renamed)
        self.assertNotEqual(renamed, documented_reason_codes(),
                            "a renamed reason code passed the table comparison")

    def test_the_audit_wires_the_container_check_into_the_read_back(self):
        binaries = locate()
        catalog = live_catalog(binaries)
        seen = {}
        real = _verify

        def spy(*args, **kwargs):
            seen["allowed"] = kwargs.get("allowed_formats")
            seen["expected"] = kwargs.get("expected_formats")
            return real(*args, **kwargs)

        with mock.patch("formats_engine.audit._verify", side_effect=spy):
            run_audit(catalog, tempfile.mkdtemp(), intents=("audio",), only="wav")
        self.assertIsNotNone(seen.get("allowed"))
        self.assertIsNotNone(seen.get("expected"))


class VersionTests(unittest.TestCase):
    """The version the package reports is part of the deliverable."""

    def test_the_package_reports_the_version_it_ships(self):
        # Deliberately pinned: changing the release means changing this line,
        # so the number cannot drift away from the package again.
        self.assertEqual(formats_engine.__version__, "1.3.2")
        completed = subprocess.run(
            [sys.executable, "-m", "formats_engine.cli", "--version"],
            capture_output=True, text=True,
            cwd=os.path.dirname(PACKAGE_DIR),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-300:])
        self.assertEqual(completed.stdout.strip(),
                         f"formats_engine {formats_engine.__version__}")

    def test_the_package_exports_its_version(self):
        self.assertIn("__version__", formats_engine.__all__)


class ReportTests(unittest.TestCase):
    def test_report_contains_the_measured_numbers(self):
        capability = {
            "generated_at": "2026-12-26T00:00:00+00:00",
            "build": {"ffmpeg": "/x/ffmpeg", "ffprobe": "/x/ffprobe",
                      "version": "9.9-test", "configuration": "--enable-libx264"},
            "counts": {"demuxers": 1, "muxers": 2, "formats_both": 1,
                       "read_extensions": 3, "write_extensions": 4,
                       "read_and_write_extensions": 2, "audio_decoders": 5,
                       "audio_encoders": 6, "video_decoders": 7,
                       "video_encoders": 8, "subtitle_decoders": 9,
                       "subtitle_encoders": 10},
            "formats": [], "extensions": {"read": {}, "write": {}}, "codecs": {},
        }
        audit = {
            "summary": {"checks": 2, "containers_attempted": 2, "containers_verified": 1,
                        "by_status": {VERIFIED: 1, FAILED: 1},
                        "by_intent": {"audio": {VERIFIED: 1, FAILED: 1}}},
            "results": [
                {"muxer": "wav", "intent": "audio", "status": VERIFIED,
                 "extension": "wav", "codecs": {"audio": "pcm_s16le"}},
                {"muxer": "bad", "intent": "audio", "status": FAILED,
                 "extension": "bad", "codecs": {}, "detail": "refused"},
            ],
        }
        text = build_report(capability, audit)
        self.assertIn("9.9-test", text)
        self.assertIn("| muxers (write) | 2 |", text)
        self.assertIn("bad", text)
        self.assertIn("What this does not cover", text)

    def test_report_without_audit_still_builds(self):
        capability = {
            "generated_at": "x",
            "build": {"ffmpeg": "f", "ffprobe": "p", "version": "v",
                      "configuration": ""},
            "counts": {key: 0 for key in (
                "demuxers", "muxers", "formats_both", "read_extensions",
                "write_extensions", "read_and_write_extensions",
                "audio_decoders", "audio_encoders", "video_decoders",
                "video_encoders", "subtitle_decoders", "subtitle_encoders")},
            "formats": [], "extensions": {"read": {}, "write": {}}, "codecs": {},
        }
        self.assertIn("measured capability report", build_report(capability, None))



def documented_run_error_codes(path=API_DOC):
    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    codes, inside = set(), False
    for line in lines:
        if line.startswith("## Run error codes"):
            inside = True
            continue
        if inside and line.startswith("## "):
            break
        if inside and line.startswith("| `") and line.count("|") >= 3:
            codes.add(line.split("`")[1])
    return codes


def _plain(path):
    return "".join(ch for ch in path if not ch.isdigit()).replace("[]", "")


def walk(document, path="", problems=None):
    """Yield (path, value) for every leaf, treating an envelope as a leaf.

    A schema-bearing dict is not walked with the contract's rules. Only the
    paths registered in `contract.EXEMPT_PATHS` may carry a schema of their
    own, and each one is handed to its registered validator: checked rather
    than trusted. A schema-bearing dict anywhere else is a failure, so no
    field can opt out of the contract by naming a schema.
    """
    if isinstance(document, dict):
        if set(document) in (set(contract.ENVELOPE_KEYS),
                             set(contract.SAMPLES_KEYS)):
            yield path, document
            return
        if "schema" in document and document["schema"] != contract.CONTRACT_VERSION:
            if path not in contract.EXEMPT_PATHS:
                if problems is not None:
                    problems.append(
                        f"{path}: a schema-bearing dict off the registered list "
                        f"({document['schema']!r})")
                return
            validator = contract.NESTED_SCHEMAS.get(document["schema"])
            if validator is None:
                if problems is not None:
                    problems.append(
                        f"{path}: unregistered nested schema {document['schema']!r}")
            else:
                for problem in validator(document):
                    if problems is not None:
                        problems.append(f"{path}: {problem}")
            return
        for key, value in document.items():
            child = f"{path}.{key}" if path else key
            yield from walk(value, child, problems)
        return
    if isinstance(document, list):
        for index, item in enumerate(document):
            yield from walk(item, f"{path}[{index}]", problems)
        return
    yield path, document



GENERIC_SAMPLES = {
    "", "this run", "a run", "one run", "the probe", "benchmark",
}


def unresolved_samples(document, name: str, result: dict | None = None,
                       audit_rows: set | None = None) -> list:
    """Every measured number must name an artefact a reader could go and open.

    The sample string is the only thing that says the work was done, so an
    invented one is worse than a wrong number: a wrong number can be measured
    again, invented provenance cannot. A sample resolves when it names
    something that exists here - a verified row of the stored audit table, or
    a file this run actually wrote.
    """

    problems = []
    for path, envelope in walk(document):
        if not isinstance(envelope, dict):
            continue
        if envelope.get("basis") != "measured":
            continue
        sample = envelope.get("sample") or ""
        if sample.strip().lower() in GENERIC_SAMPLES:
            problems.append(f"{name}:{path}: sample {sample!r} names no artefact")
            continue
        if sample.startswith("audit row "):
            key = sample.split()[2].rstrip(",")
            if "/" not in key or (audit_rows is not None and key not in audit_rows):
                problems.append(
                    f"{name}:{path}: sample names audit row {key!r}, which is not "
                    "a verified row of the stored table")
            continue
        if "output " in sample:
            # "output in.mp3 written by this job": the artefact is the first
            # word after "output ", not the rest of the sentence.
            target = sample.split("output ", 1)[1].strip().split(" ")[0]
            outputs = (result or {}).get("outputs") or []
            written = [item.get("path") if isinstance(item, dict) else item
                       for item in outputs]
            if not any(os.path.basename(str(item)) == target for item in written):
                problems.append(
                    f"{name}:{path}: sample names output {target!r}, which this "
                    "run did not write")
            continue
        problems.append(f"{name}:{path}: sample {sample!r} cannot be resolved")
    return problems


class SampleProvenanceTests(unittest.TestCase):
    """The rule that caught a measured limit with an invented probe."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        with open(os.path.join(PACKAGE_DIR, "..", "data", "audit.json"),
                  encoding="utf-8") as handle:
            audit = json.load(handle)
        cls.audit_rows = {f"{row['muxer']}/{row['intent']}"
                          for row in audit["results"]
                          if row["status"] == "verified"}
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-sample-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)
        cls.video_source = os.path.join(cls.tmp, "in.mp4")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i",
                        "testsrc=duration=1:size=64x64:rate=5",
                        "-c:v", "mpeg4", cls.video_source], check=True)

    def test_every_measured_number_in_the_stored_documents_resolves(self):
        for name, document in (("manifest", self.engine.manifest()),
                               ("capabilities", self.engine.capabilities())):
            self.assertEqual(
                unresolved_samples(document, name, audit_rows=self.audit_rows), [])

    def test_a_run_result_resolves_against_the_files_it_wrote(self):
        result = self.engine.run({
            "job_id": "sample-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "mp3"},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "ok")
        self.assertEqual(
            unresolved_samples(result, "run", result, self.audit_rows), [])

    def test_an_on_demand_measurement_resolves_on_a_foreign_table(self):
        """The consumer's state, reproduced anywhere.

        On a build whose table came from another machine every target is
        unmeasured, so the first conversion measures its row here. That is the
        only path that publishes `metrics.measurement_seconds`, and a sample
        that names the work instead of the row cannot be resolved on it.
        """

        state = tempfile.mkdtemp(prefix="formats-engine-sample-foreign-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        foreign = Engine.load(state_dir=state)
        self.assertFalse(foreign.rows_are_local)
        result = foreign.run({
            "job_id": "sample-foreign-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "mp3"},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        self.assertIsNotNone(result["metrics"].get("measurement_seconds"),
                             "the on-demand path did not measure, so this test "
                             "is not exercising the defect")
        rows = {f"{row['muxer']}/{row['intent']}"
                for row in foreign.audit_payload["results"]
                if row.get("status") == "verified"}
        self.assertEqual(
            unresolved_samples(result, "run", result, rows), [],
            "a measured number in a run result names something a reader cannot "
            "open")

    def test_a_remeasurement_resolves_against_the_row_it_re_ran(self):
        result = self.engine.measure_cost("mp3", "audio")
        self.assertEqual(
            unresolved_samples(result, "measure_cost", audit_rows=self.audit_rows), [])

    def test_an_invented_probe_is_caught(self):
        """The defect: measured, with a sample that describes a probe nobody ran."""

        fake = {"limits": {"max_parallel": contract.measured(
            4, "jobs", "2026-12-26T00:00:00+02:00",
            "concurrency probe, peak 4 of 4", "concurrency probe")}}
        problems = unresolved_samples(fake, "fake", audit_rows=self.audit_rows)
        self.assertTrue(problems, "an invented sample resolved")
        self.assertIn("concurrency probe", problems[0])

    def test_a_measured_number_naming_a_missing_audit_row_is_caught(self):
        fake = {"costs": [{"cost": {"wall_clock_seconds": contract.measured(
            0.01, "s", "2026-12-26T00:00:00+02:00",
            "audit row zzz/nonsense, 0.4 s synthetic source", "audit rows")}}]}
        problems = unresolved_samples(fake, "fake", audit_rows=self.audit_rows)
        self.assertTrue(problems)


class ShippedManifestTests(unittest.TestCase):
    """R11: the app reads the shipped manifest, so a stale one is a wrong number."""

    def test_the_shipped_manifest_equals_what_the_code_generates(self):
        path = os.path.join(os.path.dirname(__file__), "..", "manifest.json")
        self.assertTrue(os.path.exists(path), "no manifest.json shipped")
        with open(path, encoding="utf-8") as handle:
            shipped = json.load(handle)
        generated = load_engine().manifest()
        self.assertEqual(shipped, generated,
                         "the shipped manifest is stale; run "
                         "`python3 -m formats_engine.cli manifest`")


def _table_is_this_builds(engine) -> bool:
    """Whether every row in the table was measured on this build.

    Locality is a property of a row, not of the table: `_rows_for_this_build`
    believes a row's own `measured_on` over the table header, and
    `rows_are_local` says only that some verified row is local. A table can
    therefore be mixed - the shipped table on another machine starts foreign
    and gains one local row per format the first conversion measures - and a
    header comparison calls that table foreign while it is already publishing
    current costs beside `not_measured_here` ones.

    So this helper means FULLY local (a verified local row and no foreign
    row at all), and only the COUNT assertions are gated on it. The SHAPE
    assertions are not: a foreign or mixed table still has to answer with
    the right shape, row by row, and the tests that are about the foreign
    case itself are unchanged.
    """
    return bool(engine.rows_are_local and not engine.foreign_rows)


class AdvertisedTargetTests(unittest.TestCase):
    """Every target the table publishes converts, and the readback asks for
    the stream the intent promises rather than for audio every time."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-targets-")
        cls.srt = os.path.join(cls.tmp, "in.srt")
        with open(cls.srt, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:02,000\nhello\n\n"
                         "2\n00:00:02,000 --> 00:00:04,000\nworld\n")
        cls.silent = os.path.join(cls.tmp, "silent.mp4")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i",
                        "testsrc=size=320x240:rate=25:duration=2",
                        "-c:v", "mpeg4", "-an", cls.silent], check=True)

    def _run(self, job_id, source, target, intent):
        out = tempfile.mkdtemp(prefix="formats-engine-targets-out-")
        return self.engine.run({
            "job_id": job_id, "operation": "convert",
            "inputs": [{"kind": "media", "path": source}],
            "options": {"intent": intent, "target_format": target},
            "outputs_dir": out,
        })

    def test_every_published_subtitle_target_converts(self):
        costs = self.engine.capabilities()["costs"]
        advertised = sorted({
            entry["format"] for entry in costs
            if entry["intent"] == "subtitle" and entry["cost_state"] == "current"
        })
        if not advertised:
            # No subtitle row has been measured on this build. Other intents
            # may still carry current costs - locality is per row, so a mixed
            # table publishes those beside the unmeasured pairs - but every
            # row must say which it is: no cost only with not_measured_here,
            # and not_measured_here only with no cost.
            self.assertGreater(len(costs), 1,
                               "a foreign table published no declared pairs")
            for entry in costs:
                if entry["cost"] is None:
                    self.assertEqual(
                        entry["cost_state"], "not_measured_here",
                        "a row with no cost does not say it was not "
                        "measured here")
                else:
                    self.assertNotEqual(
                        entry["cost_state"], "not_measured_here",
                        "a row measured here is published as not measured "
                        "here")
            self.assertTrue(self.engine.capabilities()["costs_not_measured"],
                            "a foreign table named no gap at all")
            self.skipTest("no subtitle row was measured on this build, so "
                          "there are no current subtitle rows to convert to "
                          "here; the foreign-table shape is asserted above and "
                          "test_a_foreign_table_makes_the_engine_not_local covers "
                          "the rest")
        if _table_is_this_builds(self.engine):
            # The count held only on the machine that produced the shipped
            # table; a mixed table advertises exactly the subtitle rows it
            # has measured, however few, and each one converts below.
            self.assertGreaterEqual(len(advertised), 5,
                                    "the subtitle table shrank to nothing")
        for target in advertised:
            with self.subTest(target=target):
                result = self._run("sub-" + target, self.srt, target, "subtitle")
                self.assertEqual(result["status"], "ok",
                                 (result.get("errors") or [{}])[0].get("detail"))
                self.assertTrue(result["outputs"][0]["verified"])
                self.assertTrue(result["outputs"][0]["checks"]["streams_present"],
                                "a subtitle output was checked for audio")

    def test_a_video_with_no_audio_track_converts(self):
        for target in ("mp4", "mkv", "webm"):
            with self.subTest(target=target):
                result = self._run("silent-" + target, self.silent, target, "video")
                self.assertEqual(result["status"], "ok",
                                 (result.get("errors") or [{}])[0].get("detail"))
                self.assertTrue(result["outputs"][0]["verified"])

    def test_the_verification_rule_names_the_checks_that_are_computed(self):
        manifest = self.engine.manifest()
        for key in contract.CHECK_KEYS:
            self.assertIn(key, manifest["verification_rule"])
        self.assertNotIn("integrity_checked", manifest["verification_rule"])
        self.assertEqual(len(contract.CHECK_KEYS), 4)


class ManifestKindTests(unittest.TestCase):
    """A kind the run result carries must be a kind the manifest declares."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.manifest = cls.engine.manifest()

    def test_every_produced_kind_is_declared(self):
        declared = {entry["kind"] for entry in self.manifest["produces"]}
        for operation in self.manifest["operations"]:
            if operation["id"] != "convert":
                continue
            missing = set(operation["produces"]) - declared
            self.assertFalse(
                missing,
                "the convert operation produces kinds the manifest does not "
                f"declare: {sorted(missing)}; declared: {sorted(declared)}")

    def test_a_real_run_carries_only_declared_kinds(self):
        declared = {entry["kind"] for entry in self.manifest["produces"]}
        tmp = tempfile.mkdtemp(prefix="formats-engine-kinds-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        picture = os.path.join(tmp, "silent.mp4")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i",
                        "testsrc=size=160x120:rate=15:duration=1",
                        "-c:v", "mpeg4", "-an", picture], check=True)
        for target, intent, media in (("flac", "audio", source),
                                      ("mkv", "video", picture)):
            with self.subTest(intent=intent):
                out = tempfile.mkdtemp(prefix="formats-engine-kinds-out-")
                result = self.engine.run({
                    "job_id": "kind-" + target, "operation": "convert",
                    "inputs": [{"kind": "media", "path": media}],
                    "options": {"intent": intent, "target_format": target},
                    "outputs_dir": out})
                self.assertEqual(result["status"], "ok",
                                 (result.get("errors") or [{}])[0].get("detail"))
                for output in result["outputs"]:
                    self.assertIn(output["kind"], declared,
                                  "the run produced a kind the manifest does "
                                  "not declare")


class CodecAliasTests(unittest.TestCase):
    """A codec name and a decoder name are not always the same word."""

    def test_a_codec_known_by_another_name_is_decodeable(self):
        catalog = load_engine().catalog
        decoders = catalog._decoders_by_kind.get("audio", set())
        if "dca" in decoders:
            self.assertTrue(catalog.audio_decoder_available("dts"),
                            "dts is not recognised although this build has dca")
        if "g722" in decoders:
            self.assertTrue(catalog.audio_decoder_available("adpcm_g722"),
                            "adpcm_g722 is not recognised although this build "
                            "has g722")

    def test_a_codec_the_build_lacks_is_still_refused(self):
        self.assertFalse(load_engine().catalog.audio_decoder_available(
            "no_such_codec_at_all"))


class IdentityContentTests(unittest.TestCase):
    """The identity must be about the bytes, not the version string."""

    def test_two_shims_of_one_size_have_different_identities(self):
        from formats_engine.ffmpeg import Binaries, build_identity
        directory = tempfile.mkdtemp(prefix="formats-engine-shim-")
        first = os.path.join(directory, "ffmpeg-a")
        second = os.path.join(directory, "ffmpeg-b")
        probe_a = os.path.join(directory, "ffprobe-a")
        probe_b = os.path.join(directory, "ffprobe-b")
        for path, payload in ((first, b"A" * 4096), (second, b"B" * 4096),
                              (probe_a, b"C" * 2048), (probe_b, b"C" * 2048)):
            with open(path, "wb") as handle:
                handle.write(payload)
        one = build_identity(Binaries(ffmpeg=first, ffprobe=probe_a,
                                      version="9.1", configuration="same"))
        two = build_identity(Binaries(ffmpeg=second, ffprobe=probe_b,
                                      version="9.1", configuration="same"))
        self.assertNotEqual(one, two,
                            "two different binaries of one size got one identity")


class TailCheckTests(unittest.TestCase):
    """A container that cannot be checked is not a container that is damaged."""

    def test_a_container_without_tail_timestamps_is_not_called_damaged(self):
        from formats_engine.probe import probe_file
        catalog = live_catalog()
        directory = tempfile.mkdtemp(prefix="formats-engine-tail-")
        path = os.path.join(directory, "x.apm")
        subprocess.run([catalog.binaries.ffmpeg, "-hide_banner", "-loglevel",
                        "error", "-y", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=0.4", "-map", "0:a:0",
                        "-c:a", "adpcm_ima_apm", "-strict", "-2", "-f", "apm",
                        path], check=True)
        info = probe_file(path, catalog.binaries, catalog)
        self.assertNotEqual(info.status, "damaged",
                            "a file with no tail timestamps was called damaged")
        self.assertEqual(info.reason, "tail_unverified")


class TruncationTests(unittest.TestCase):
    """A cut file must read damaged, not ready, in every container that can be
    shown to be complete at all."""

    def _probe(self, path):
        from formats_engine.probe import probe_file
        engine = load_engine()
        return probe_file(path, engine.catalog.binaries, engine.catalog,
                          deep=True)

    def _cut(self, full, fraction, path):
        size = os.path.getsize(full)
        with open(full, "rb") as source, open(path, "wb") as target:
            target.write(source.read(int(size * fraction)))
        return path

    def test_apm_reads_ready_when_whole_and_damaged_when_cut(self):
        directory = tempfile.mkdtemp(prefix="formats-engine-cut-")
        full = os.path.join(directory, "whole.apm")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=10", "-map", "0:a:0",
                        "-c:a", "adpcm_ima_apm", "-strict", "-2", "-f", "apm",
                        full], check=True)
        whole = self._probe(full)
        self.assertEqual(whole.status, "ready",
                         "an intact apm file did not read ready")
        self.assertEqual(whole.reason, "tail_unverified")
        kept = self._cut(full, 0.9, os.path.join(directory, "cut-90.apm"))
        self.assertEqual(self._probe(kept).status, "ready",
                         "an apm file cut to 90% was called damaged")
        for fraction in (0.8, 0.6):
            cut = self._cut(full, fraction, os.path.join(
                directory, f"cut-{int(fraction * 100)}.apm"))
            info = self._probe(cut)
            self.assertEqual(info.status, "damaged",
                             f"an apm file cut to {fraction:.0%} read "
                             f"{info.status}/{info.reason}")

    def test_a_container_whose_duration_is_not_its_audio_is_not_published(self):
        """roq and swf cannot be shown complete, so they are not advertised."""

        engine = load_engine()
        advertised = {(entry["format"], entry["intent"])
                      for entry in engine.capabilities()["costs"]
                      if entry["cost_state"] == "current"}
        for name in ("roq", "swf"):
            self.assertNotIn((name, "audio"), advertised,
                             f"{name} audio is published although a truncated "
                             "file in it cannot be told from a complete one")


class LaunderingTests(unittest.TestCase):
    """One measured row must not relabel the rows the job never touched."""

    def _foreign_state(self, state):
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        # A foreign table is one whose rows were measured on another build:
        # rewriting the header alone would leave rows that still say where they
        # came from, and the engine believes a row over a header.
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])
                            if (row.get("muxer"), row.get("intent")) != ("flac", "audio")]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        return audit

    def test_a_measured_row_does_not_relabel_the_table(self):
        state = tempfile.mkdtemp(prefix="formats-engine-launder-")
        before = self._foreign_state(state)
        untouched = {f"{row['muxer']}/{row['intent']}": row
                     for row in before["results"]}
        engine = Engine.load(state_dir=state)
        self.assertFalse(engine.rows_are_local)
        published_before = engine.capabilities()["costs"]
        self.assertTrue(all(row["cost_state"] == "not_measured_here"
                            for row in published_before),
                        "a foreign table published costs before any job")
        self.assertIsNone(published_before[0]["cost"])

        tmp = tempfile.mkdtemp(prefix="formats-engine-launder-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = engine.run({"job_id": "launder-1", "operation": "convert",
                             "inputs": [{"kind": "media", "path": source}],
                             "options": {"intent": "audio",
                                         "target_format": "flac"},
                             "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok")

        with open(engine.paths["audit"], "r", encoding="utf-8") as handle:
            on_disk = json.load(handle)
        self.assertEqual((on_disk.get("build") or {}).get("identity"),
                         "0000000000000000",
                         "one measured row rewrote the table's build identity")
        self.assertEqual(len(on_disk["results"]), len(before["results"]) + 1,
                         "the rows the job never touched were dropped")

        # The row the job never touched is the one that was being lied about.
        row = untouched.get("mp3/audio")
        if row is not None:
            kept = {f"{item['muxer']}/{item['intent']}": item
                    for item in on_disk["results"]}["mp3/audio"]
            self.assertEqual(kept.get("measured_by"), row.get("measured_by"),
                             "an untouched row's provenance was rewritten")
            self.assertEqual(kept.get("measured_on"), row.get("measured_on"),
                             "an untouched row was stamped as measured here")

        # This assertion changed shape in r45 and the property did not. It used
        # to read `len(published) == 1` - a foreign table published exactly one
        # row, the one this job measured - because a foreign table published
        # one row in total. r45 made a foreign build publish one row per
        # declared pair, so "one row" is now "one row carrying a cost", and the
        # other rows must still be named unmeasured. What is protected is
        # unchanged: rows this build did not measure are never published as
        # costs. Only the shape they arrive in moved.
        published = engine.capabilities()["costs"]
        measured = [row for row in published if row["cost"] is not None]
        self.assertEqual(len(measured), 1,
                         "rows measured elsewhere were published as costs")
        self.assertEqual(measured[0]["format"], "flac")
        self.assertEqual(
            sum(1 for row in published if row["cost_state"] == "not_measured_here"),
            len(published) - 1,
            "the pairs this build has not measured stopped being declared")

    def test_an_absent_audit_file_still_converts(self):
        # A store whose audit table was never written, or was deleted by a
        # reader tidying up: the capability answer must not promise a
        # conversion that then raises on the first job. The path is named
        # explicitly because seeding would otherwise put the shipped table
        # back and the engine would never see the absent case.
        state = tempfile.mkdtemp(prefix="formats-engine-noaudit-")
        engine = Engine.load(state_dir=state)
        absent = os.path.join(os.path.dirname(engine.paths["audit"]),
                              "audit-absent.json")
        self.assertFalse(os.path.exists(absent))
        fresh = Engine.load(state_dir=state, audit_path=absent)
        operations = {entry["id"]: entry
                      for entry in fresh.capabilities()["operations"]}
        self.assertTrue(operations["convert"]["available"])
        tmp = tempfile.mkdtemp(prefix="formats-engine-noaudit-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = fresh.run({"job_id": "noaudit-1", "operation": "convert",
                            "inputs": [{"kind": "media", "path": source}],
                            "options": {"intent": "audio",
                                        "target_format": "flac"},
                            "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok",
                         str((result.get("errors") or [{}])[0].get("detail")))
        # The row measured by that job is written to the table the app named,
        # so the next start has it instead of measuring again.
        self.assertTrue(os.path.exists(absent))


class OperationAvailabilityTests(unittest.TestCase):
    """available is about the build, and an unavailable operation says why."""

    def test_every_operation_carries_a_reason_field(self):
        capabilities = load_engine().capabilities()
        for entry in capabilities["operations"]:
            self.assertEqual(set(entry), {"id", "available", "reason"},
                             f"{entry.get('id')} does not report a reason field")
            if entry["available"]:
                self.assertIsNone(entry["reason"],
                                  f"{entry['id']} is available and explains why not")
            else:
                self.assertTrue(entry["reason"],
                                f"{entry['id']} is unavailable with no reason")

    def test_an_empty_table_does_not_make_conversion_unavailable(self):
        """Nothing measured yet is a state, not a missing capability."""

        state = tempfile.mkdtemp(prefix="formats-engine-ops-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        fresh = Engine.load(state_dir=state)
        published = fresh.capabilities()["costs"]
        self.assertTrue(published, "an unmeasured build published no row")
        self.assertTrue(all(row["cost_state"] == "not_measured_here"
                            for row in published),
                        "an unmeasured build published a cost")
        self.assertIsNone(published[0]["cost"])
        operations = {entry["id"]: entry for entry in
                      fresh.capabilities()["operations"]}
        self.assertTrue(operations["convert"]["available"],
                        "an unmeasured build reported that it cannot convert")


class LiveMeaningTests(unittest.TestCase):
    """rows_are_local means a verified table for this build, not that a run
    happened. It is not the contract's `live`; see LiveFlagTests."""

    def test_a_table_with_no_verified_row_is_not_live(self):
        state = tempfile.mkdtemp(prefix="formats-engine-live-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        audit["results"] = []
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        empty = Engine.load(state_dir=state)
        header = (audit.get("build") or {}).get("identity")
        if empty.build_identity == header:
            self.assertEqual(empty.build_identity, header,
                             "the identity matched, so this test is about the rows")
        else:
            # On a machine that did not measure the shipped table the identity
            # does not match, and that is the engine being right. The behaviour
            # under test - no verified row means not local - is asserted below
            # either way, so the precondition is only a note here.
            self.assertNotEqual(empty.build_identity, header,
                                "a foreign table claimed this build's identity")
        self.assertFalse(empty.rows_are_local,
                         "an engine with no verified row reported itself local")
        self.assertFalse(empty.capabilities()["live"])


class DroppedStreamTests(unittest.TestCase):
    """A conversion that drops streams says which ones."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-dropped-")
        cls.source = os.path.join(cls.tmp, "many.mkv")
        subtitle = os.path.join(cls.tmp, "s.srt")
        with open(subtitle, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:01,000\nhello\n")
        subprocess.run([
            locate().ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=1",
            "-i", subtitle, "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
            "-map", "3:s:0", "-c:v", "mpeg4", "-c:a", "aac", "-c:s", "srt",
            cls.source], check=True)

    def test_the_result_names_the_streams_it_did_not_carry(self):
        out = tempfile.mkdtemp(prefix="formats-engine-dropped-out-")
        result = self.engine.run({
            "job_id": "dropped-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "video", "target_format": "mp4"},
            "outputs_dir": out})
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        text = " ".join(result["warnings"])
        self.assertIn("audio track", text,
                      "an audio track was dropped and nothing said so")
        self.assertIn("subtitle track", text,
                      "a subtitle track was dropped and nothing said so")


class TableRecoveryTests(unittest.TestCase):
    """A table that cannot be parsed must not brick the engine."""

    def test_a_truncated_audit_table_is_remeasured_not_raised(self):
        state = tempfile.mkdtemp(prefix="formats-engine-recover-")
        engine = Engine.load(state_dir=state)
        audit_path = engine.paths["audit"]
        with open(audit_path, "r", encoding="utf-8") as handle:
            whole = handle.read()
        with open(audit_path, "w", encoding="utf-8") as handle:
            handle.write(whole[: len(whole) // 2])
        recovered = Engine.load(state_dir=state)
        self.assertFalse(recovered.rows_are_local,
                         "a truncated table was reported local")
        recovered_costs = recovered.capabilities()["costs"]
        self.assertTrue(all(row["cost_state"] == "not_measured_here"
                            for row in recovered_costs),
                        "a recovered build published a cost")
        self.assertTrue(all(row["cost"] is None for row in recovered_costs))
        # The engine is usable: the first conversion measures its own row and
        # the table on disk is rewritten through the atomic path.
        tmp = tempfile.mkdtemp(prefix="formats-engine-recover-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = recovered.run({"job_id": "recover-1", "operation": "convert",
                                "inputs": [{"kind": "media", "path": source}],
                                "options": {"intent": "audio",
                                            "target_format": "flac"},
                                "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        with open(audit_path, "r", encoding="utf-8") as handle:
            json.load(handle)

    def test_a_failed_write_leaves_the_previous_table_intact(self):
        from formats_engine.audit import atomic_write
        directory = tempfile.mkdtemp(prefix="formats-engine-atomic-")
        path = os.path.join(directory, "audit.json")
        atomic_write(path, {"schema": "one", "results": [1, 2, 3]})
        with open(path, "r", encoding="utf-8") as handle:
            before = handle.read()

        class Exploding(dict):
            def items(self):
                raise RuntimeError("the writer died mid-table")

        with self.assertRaises(RuntimeError):
            atomic_write(path, Exploding(schema="two"))
        with open(path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before,
                             "a failed write damaged the previous table")
        leftovers = [name for name in os.listdir(directory)
                     if name.startswith(".") and ".tmp-" in name]
        self.assertFalse(leftovers, f"a temporary file was left behind: {leftovers}")


class OnDemandMeasurementTests(unittest.TestCase):
    """A target outside the advertised set is measured once, and says so."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-ondemand-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def test_a_target_with_no_measured_row_is_measured_then_run(self):
        engine = load_engine()
        dropped = [engine.audit.pop(key) for key in list(engine.audit)
                   if key[1] == "audio" and key[0] == "flac"]
        self.assertTrue(dropped, "the flac audio row was not in the table")
        out = tempfile.mkdtemp(prefix="formats-engine-ondemand-out-")
        result = engine.run({
            "job_id": "ondemand-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "flac"},
            "outputs_dir": out})
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        self.assertIn("measurement_seconds", result["metrics"],
                      "the measurement the job paid for is not reported")
        self.assertGreater(result["metrics"]["measurement_seconds"]["value"], 0)
        self.assertTrue(any("measured before this job ran" in warning
                            for warning in result["warnings"]))


class FailedMeasurementTests(unittest.TestCase):
    """A measurement that fails leaves the refusal and publishes nothing."""

    def test_a_row_that_does_not_measure_keeps_its_refusal(self):
        state = tempfile.mkdtemp(prefix="formats-engine-failmeasure-")
        engine = Engine.load(state_dir=state)
        for key in [key for key in engine.audit if key[0] == "flac"]:
            engine.audit.pop(key)
        tmp = tempfile.mkdtemp(prefix="formats-engine-failmeasure-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)

        class FailedRow:
            def as_dict(self):
                return {"status": "failed", "detail": "the row did not verify"}

        with mock.patch("formats_engine.api.run_audit",
                        return_value=[FailedRow()]):
            result = engine.run({
                "job_id": "failmeasure-1", "operation": "convert",
                "inputs": [{"kind": "media", "path": source}],
                "options": {"intent": "audio", "target_format": "flac"},
                "outputs_dir": tmp})
        self.assertEqual(result["status"], "failed",
                         "a failed measurement still returned ok")
        self.assertTrue(result["errors"], "a failed measurement returned no error")
        self.assertFalse(engine.verified_here("flac", "audio")["verified"],
                         "a row was published because a measurement was tried")


class StaleClaimTests(unittest.TestCase):
    """A lock whose process is gone must not make an output unreachable."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-claim-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def _job(self, out, job_id):
        return {"job_id": job_id, "operation": "convert",
                "inputs": [{"kind": "media", "path": self.source}],
                "options": {"intent": "audio", "target_format": "flac"},
                "outputs_dir": out}

    def test_a_dead_process_lock_is_taken_over(self):
        out = tempfile.mkdtemp(prefix="formats-engine-claim-out-")
        lock = os.path.join(out, "in.flac.lock")
        # No `true` on Windows: the interpreter itself is the portable
        # process that exits at once and leaves a dead pid behind.
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        with open(lock, "w", encoding="ascii") as handle:
            handle.write("%d 0\n" % dead.pid)
        result = self.engine.run(self._job(out, "stale-1"))
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        self.assertFalse(os.path.exists(lock), "the stale claim was left behind")

    def test_the_liveness_probe_does_not_touch_the_process_it_asks_about(self):
        """A probe must not be able to terminate what it is probing."""

        # The spy covers both entry points that can reach a pid from a lock:
        # the probe itself and the stale-lock decision that calls it. It does
        # not watch every module in the package; a probe reintroduced elsewhere
        # would need its own test.
        if os.name == "nt":  # pragma: no cover - the Windows runner
            called = []
            original = api.os.kill

            def spy(*args, **kwargs):
                called.append(args)
                return original(*args, **kwargs)

            api.os.kill = spy
            try:
                self.assertTrue(api.process_is_alive(os.getpid()))
                lock = os.path.join(tempfile.mkdtemp(prefix="probe-"), "x.lock")
                with open(lock, "w", encoding="ascii") as handle:
                    handle.write(f"{os.getpid()} 0\n")
                self.assertFalse(api._lock_is_stale(lock))
            finally:
                api.os.kill = original
            self.assertEqual(called, [],
                             "the liveness probe signalled the process it "
                             "was asked about")
        else:
            self.assertTrue(api.process_is_alive(os.getpid()))
        self.assertTrue(api.process_is_alive(os.getpid()),
                        "the process the probe was asked about is gone")

    def test_two_conversions_to_one_destination_both_return(self):
        """The product behaviour the Windows probe broke."""

        out = tempfile.mkdtemp(prefix="formats-engine-twice-out-")
        first = self.engine.run(self._job(out, "twice-1"))
        second = self.engine.run(self._job(out, "twice-2"))
        self.assertEqual(first["status"], "ok",
                         (first.get("errors") or [{}])[0].get("detail"))
        self.assertEqual(second["status"], "ok",
                         (second.get("errors") or [{}])[0].get("detail"))

    def test_the_stale_lock_path_needs_no_signal_to_be_deliverable(self):
        """Staleness is decided by asking, not by sending."""

        out = tempfile.mkdtemp(prefix="formats-engine-claim-out-")
        lock = os.path.join(out, "x.lock")
        for content, stale in ((f"{os.getpid()} 0\n", False),
                               ("999999 0\n", True),
                               ("not a pid\n", True),
                               ("", True)):
            with open(lock, "w", encoding="ascii") as handle:
                handle.write(content)
            self.assertEqual(api._lock_is_stale(lock), stale, content)

    def test_a_live_lock_is_refused_and_the_file_is_named(self):
        out = tempfile.mkdtemp(prefix="formats-engine-claim-out-")
        lock = os.path.join(out, "in.flac.lock")
        with open(lock, "w", encoding="ascii") as handle:
            handle.write("%d 0\n" % os.getpid())
        result = self.engine.run(self._job(out, "stale-2"))
        self.assertEqual(result["status"], "failed")
        codes = [error["code"] for error in result["errors"]]
        self.assertIn("destination_busy", codes)
        detail = result["errors"][0]["detail"]
        self.assertIn(lock, detail, "the refusal does not name the lock file")
        os.remove(lock)


class BuildIdentityTests(unittest.TestCase):
    """A table measured on another build must not be published, and the launch
    must not wait for a measurement to say so."""

    def _foreign(self, state):
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        # The rows have to be foreign too, not only the header: a row that
        # records which build measured it is believed over the table it sits
        # in, so a header-only fake leaves rows this build did measure.
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)

    def test_a_matching_table_is_local_and_measures_nothing(self):
        # Holds only on the machine that measured the shipped table: the name of
        # the test is the precondition. On any other machine the table is
        # foreign, correctly, and test_a_foreign_table_makes_the_engine_not_local
        # is the test for that case.
        if not _table_is_this_builds(load_engine()):
            self.skipTest("the shipped table was measured on another build, so "
                          "there is no matching table to be local here")
        state = tempfile.mkdtemp(prefix="formats-engine-identity-")
        started = time.monotonic()
        engine = Engine.load(state_dir=state)
        elapsed = time.monotonic() - started
        self.assertTrue(engine.rows_are_local)
        self.assertFalse(engine.measured_here, "a valid table was measured again")
        self.assertLess(elapsed, 10, "a valid table took seconds to load")
        self.assertTrue(engine.capabilities()["costs"])

    def test_a_foreign_table_makes_the_engine_not_local(self):
        state = tempfile.mkdtemp(prefix="formats-engine-identity-")
        self._foreign(state)
        other = Engine.load(state_dir=state)
        self.assertFalse(other.rows_are_local, "a foreign table reported itself local")
        self.assertFalse(other.capabilities()["live"])
        published = other.capabilities()["costs"]
        self.assertTrue(published, "a foreign table published nothing at all")
        self.assertTrue(all(row["cost_state"] == "not_measured_here"
                            for row in published),
                        "a foreign table published a cost for this build")
        self.assertEqual(published[0]["cost_state"], "not_measured_here")
        self.assertIsNone(published[0]["cost"],
                          "a foreign table published a cost for this build")
        self.assertIsNone(published[0]["samples"],
                          "an entry that measured nothing carried a sample")
        self.assertTrue(published[0]["note"].strip())

    def test_a_foreign_table_loads_without_measuring(self):
        state = tempfile.mkdtemp(prefix="formats-engine-identity-")
        self._foreign(state)
        started = time.monotonic()
        engine = Engine.load(state_dir=state)
        elapsed = time.monotonic() - started
        self.assertFalse(engine.measured_here,
                         "the launch measured the build before it answered")
        self.assertLess(elapsed, 5,
                        "the launch blocked for a measurement the user reads "
                        "as a hang")

    def test_an_unmeasured_format_is_reported_without_measuring_it(self):
        state = tempfile.mkdtemp(prefix="formats-engine-identity-")
        self._foreign(state)
        engine = Engine.load(state_dir=state)
        status = engine.verified_here("flac", "audio")
        self.assertFalse(status["verified"])
        self.assertIn("not_measured_here", status["reason"])
        self.assertFalse(engine.measured_here, "asking about a format measured it")

    def test_an_unmeasured_format_converts_and_is_remembered(self):
        """The first use of a format measures it; the next launch knows it."""

        state = tempfile.mkdtemp(prefix="formats-engine-identity-")
        self._foreign(state)
        engine = Engine.load(state_dir=state)
        tmp = tempfile.mkdtemp(prefix="formats-engine-identity-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = engine.run({
            "job_id": "identity-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": source}],
            "options": {"intent": "audio", "target_format": "flac"},
            "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok",
                         "an unmeasured format came back as unsupported: "
                         + str((result.get("errors") or [{}])[0].get("detail")))
        self.assertGreater(result["metrics"]["measurement_seconds"]["value"], 0)
        self.assertTrue(engine.verified_here("flac", "audio")["verified"])
        again = Engine.load(state_dir=state)
        self.assertTrue(again.rows_are_local,
                        "the row measured on demand was not in the table the "
                        "next launch read")
        self.assertTrue(again.verified_here("flac", "audio")["verified"])
        self.assertFalse(again.measured_here)

    def test_routing_never_uses_a_foreign_row(self):
        """A foreign table must not make a job eligible; a row measured here can."""

        state = tempfile.mkdtemp(prefix="formats-engine-identity-")
        self._foreign(state)
        engine = Engine.load(state_dir=state)
        tmp = tempfile.mkdtemp(prefix="formats-engine-identity-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = engine.run({"job_id": "identity-2", "operation": "convert",
                             "inputs": [{"kind": "media", "path": source}],
                             "options": {"intent": "audio", "target_format": "flac"},
                             "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok")
        row = engine.audit[("flac", "audio")]
        self.assertTrue(row.get("measured_here"),
                        "the job routed on a row this build did not measure")
        self.assertTrue(engine.rows_are_local,
                        "the engine measured a row and still reported it foreign")


def shipped_path_walker(pattern, offenders):
    """Collect machine paths in a shipped document, one leaf exempt by path."""

    def walk(node, path, document):
        if isinstance(node, dict):
            for key, value in node.items():
                # One leaf is exempt, by path and not by name: the FFmpeg
                # configuration string is the binary's own text and part of its
                # identity, and a prefix in it names how that binary was
                # compiled. A future field called `configuration` anywhere else
                # does not inherit the exemption.
                if (key == "configuration" and path.endswith(".build")
                        and isinstance(value, str)):
                    continue
                walk(value, f"{path}.{key}", document)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]", document)
        elif isinstance(node, str):
            for match in pattern.finditer(node):
                offenders.append(f"{document} {path}: {match.group(0).strip()}")

    return walk


def declared_set_gaps(tree, declared):
    """Files present but not covered, and paths covered but absent."""

    def skipped(relative):
        return any(part in ("__pycache__", ".git")
                   for part in relative.split("/")[:-1])

    covered = set()
    for entry in declared:
        target = os.path.join(tree, entry)
        if os.path.isdir(target):
            for base, directories, files in os.walk(target):
                directories[:] = [name for name in directories
                                  if name not in ("__pycache__", ".git")]
                for name in files:
                    relative = os.path.relpath(os.path.join(base, name),
                                               tree).replace(os.sep, "/")
                    if skipped(relative):
                        continue
                    covered.add(relative)
        else:
            covered.add(entry)
    present = set()
    for base, directories, files in os.walk(tree):
        directories[:] = [name for name in directories
                          if name not in ("__pycache__", ".git")]
        for name in files:
            relative = os.path.relpath(os.path.join(base, name),
                                       tree).replace(os.sep, "/")
            if skipped(relative) or relative == "manifest.json":
                continue
            present.add(relative)
    return sorted(present - covered), sorted(covered - present)


class Contract14Tests(unittest.TestCase):
    """The four contract changes, each as a test rather than a sentence."""

    def test_the_name_is_an_identifier_and_a_bad_one_is_refused(self):
        name = contract.engine_name()
        self.assertEqual(name, "formats")
        self.assertRegex(name, contract.NAME_PATTERN)
        self.assertGreaterEqual(len(name), contract.NAME_MIN)
        self.assertLessEqual(len(name), contract.NAME_MAX)
        self.assertNotIn(name, contract.RESERVED_NAMES)
        for bad in ("TTS", "engine", "x", "a-b-", "a_b", "-ab", "a..b",
                    "formats-engine-", "two words", "a" * 41):
            with self.assertRaises(ValueError, msg=f"{bad!r} was accepted"):
                contract.engine_name(bad)

    def test_the_manifest_carries_the_identifier_and_the_volatility_claim(self):
        manifest = load_engine().manifest()
        self.assertEqual(manifest["name"], contract.engine_name())
        self.assertIn("live_volatile", manifest)
        self.assertIsInstance(manifest["live_volatile"], list)
        self.assertEqual(manifest["live_volatile"], [])

    def test_live_changes_nothing_because_the_manifest_says_so(self):
        engine = load_engine()
        quiet = engine.capabilities(live=False)
        loud = engine.capabilities(live=True)
        self.assertEqual(json.dumps(quiet, sort_keys=True),
                         json.dumps(loud, sort_keys=True),
                         "live changed the answer while live_volatile is empty")
        self.assertEqual(engine.capabilities(), quiet)

    def test_the_build_matches_the_shared_vector(self):
        """The layer recomputes `build` before it trusts a package."""

        root = tempfile.mkdtemp(prefix="formats-engine-vector-")
        os.makedirs(os.path.join(root, "b"))
        with open(os.path.join(root, "a.txt"), "wb") as handle:
            handle.write(b"a\n")
        with open(os.path.join(root, "b", "c.txt"), "wb") as handle:
            handle.write(b"b\n")
        built = contract.tree_build(root, paths=("a.txt", "b/c.txt"))
        self.assertTrue(built.endswith("+3637ddbd6c31"), built)

    def test_the_shipped_set_is_declared_and_covers_the_tree(self):
        """The declaration is checkable in both directions."""

        manifest = load_engine().manifest()
        declared = manifest["shipped_paths"]
        self.assertTrue(declared, "no shipped set is declared")
        self.assertEqual(declared, sorted(declared), "not sorted")
        self.assertEqual(len(declared), len(set(declared)), "duplicates")
        tree = os.path.dirname(PACKAGE_DIR)
        for entry in declared:
            self.assertFalse(entry.startswith("./"), entry)
            self.assertFalse(entry.endswith("/"), entry)
            self.assertNotIn("\\", entry, entry)
            self.assertTrue(os.path.exists(os.path.join(tree, entry)),
                            f"declared path {entry} does not exist")
        undeclared, missing = declared_set_gaps(tree, declared)
        self.assertEqual(
            undeclared, [],
            "the tree in front of this check is not a package: it carries "
            f"build output ({', '.join(undeclared)}). pack.sh deletes build "
            "output before it runs this check, so those files cannot ship; "
            "their presence means this is a working tree, not the package. "
            "See pack.sh.")
        self.assertEqual(missing, [], "declared files do not ship")

    def test_a_stray_pyc_is_seen_by_the_declared_set_check(self):
        """The check and the build use one rule about build output."""

        tree = tempfile.mkdtemp(prefix="formats-engine-declared-")
        os.makedirs(os.path.join(tree, "pkg"))
        with open(os.path.join(tree, "pkg", "a.txt"), "wb") as handle:
            handle.write(b"a\n")
        undeclared, missing = declared_set_gaps(tree, ("pkg",))
        self.assertEqual((undeclared, missing), ([], []))
        with open(os.path.join(tree, "stray.pyc"), "wb") as handle:
            handle.write(b"bytecode")
        undeclared, _ = declared_set_gaps(tree, ("pkg",))
        self.assertEqual(undeclared, ["stray.pyc"],
                         "a shipped .pyc was invisible to the coverage check")
        os.makedirs(os.path.join(tree, "pkg", "__pycache__"))
        with open(os.path.join(tree, "pkg", "__pycache__", "x.pyc"), "wb") as h:
            h.write(b"cache")
        undeclared, _ = declared_set_gaps(tree, ("pkg",))
        self.assertEqual(undeclared, ["stray.pyc"],
                         "__pycache__ contents were reported as shipped")

    def test_build_output_is_skipped_by_path_and_nothing_else(self):
        """A .pyc outside __pycache__ is a file the package ships.

        Skipping by suffix would let a package that accidentally ships bytecode
        keep it out of the build, so the build would cover less than the
        archive holds and nobody would see it.
        """

        root = tempfile.mkdtemp(prefix="formats-engine-pyc-")
        os.makedirs(os.path.join(root, "pkg"))
        with open(os.path.join(root, "pkg", "a.txt"), "wb") as handle:
            handle.write(b"a\n")
        clean = contract.tree_build(root, paths=("pkg",))
        with open(os.path.join(root, "pkg", "stray.pyc"), "wb") as handle:
            handle.write(b"bytecode")
        self.assertNotEqual(contract.tree_build(root, paths=("pkg",)), clean,
                            "a shipped .pyc outside __pycache__ was skipped")
        os.makedirs(os.path.join(root, "pkg", "__pycache__"))
        with open(os.path.join(root, "pkg", "__pycache__", "a.pyc"), "wb") as fh:
            fh.write(b"cache")
        with_pycache = contract.tree_build(root, paths=("pkg",))
        with open(os.path.join(root, "pkg", "__pycache__", "b.pyc"), "wb") as fh:
            fh.write(b"cache")
        self.assertEqual(contract.tree_build(root, paths=("pkg",)), with_pycache,
                         "__pycache__ contents moved the build")

    def test_an_undeclared_file_does_not_move_the_build(self):
        """The build covers the declared set, not whatever is in the tree."""

        root = tempfile.mkdtemp(prefix="formats-engine-undeclared-")
        os.makedirs(os.path.join(root, "pkg"))
        with open(os.path.join(root, "pkg", "a.txt"), "wb") as handle:
            handle.write(b"a\n")
        before = contract.tree_build(root, paths=("pkg",))
        with open(os.path.join(root, "undeclared.txt"), "wb") as handle:
            handle.write(b"not shipped")
        self.assertEqual(contract.tree_build(root, paths=("pkg",)), before,
                         "an undeclared file moved the build")

    def test_the_build_is_recomputable_and_moves_with_the_tree(self):
        manifest = load_engine().manifest()
        build = manifest["build"]
        self.assertRegex(build, r"^%s\+[0-9a-f]{12}$"
                         % re.escape(manifest["version"]))
        self.assertEqual(build, contract.tree_build(),
                         "the manifest's build is not the tree's")
        tree = os.path.dirname(PACKAGE_DIR)
        copy = tempfile.mkdtemp(prefix="formats-engine-build-")
        root = os.path.join(copy, "formats-engine")
        shutil.copytree(tree, root,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.assertEqual(contract.tree_build(root), build,
                         "the same tree packed twice gave two builds")
        with open(os.path.join(root, "README.md"), "a", encoding="utf-8") as fh:
            fh.write("\none more line\n")
        self.assertNotEqual(contract.tree_build(root), build,
                            "a changed tree kept the same build")
        # Moved inside a declared directory: the path is part of the hash, so
        # the same bytes at another path are another build. A file moved out of
        # the declared set is a different failure - the set no longer covers it.
        os.rename(os.path.join(root, "docs", "API.md"),
                  os.path.join(root, "docs", "API2.md"))
        self.assertNotEqual(contract.tree_build(root), build,
                            "a moved file kept the same build")

    def test_no_shipped_file_names_the_machine_that_made_it(self):
        """A shipped file that carries this machine's paths breaks elsewhere."""

        tree = os.path.dirname(PACKAGE_DIR)
        offenders = []
        pattern = re.compile(r"(?:^|[\s\"'(\[])(/opt/|/home/|/Users/|/var/|"
                             r"/workspace/|[A-Za-z]:\\)")
        walk = shipped_path_walker(pattern, offenders)
        for base, directories, files in os.walk(tree):
            directories[:] = [name for name in directories
                              if name not in ("__pycache__", ".git")]
            for name in files:
                if name.endswith(".pyc") or name.endswith(".py"):
                    continue
                path = os.path.join(base, name)
                relative = os.path.relpath(path, tree)
                if relative.split(os.sep)[0] in ("tools", "tests", "docs"):
                    continue
                with open(path, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
                if name.endswith(".json"):
                    walk(json.loads(text), "$", relative)
                else:
                    for match in pattern.finditer(text):
                        offenders.append(f"{relative}: {match.group(0).strip()}")
        self.assertEqual(offenders, [],
                         "a shipped file names a path of the machine that made "
                         "it: " + "; ".join(offenders[:5]))

    def test_a_corrupt_capability_table_does_not_stop_the_engine(self):
        """A table that cannot be parsed is treated as absent, not fatal.

        The docstring has said so since the branch was written; the branch
        called a function the module never imported, so a corrupt table meant
        the app never started again - the outcome the branch exists to prevent.
        """

        state = tempfile.mkdtemp(prefix="formats-engine-corrupt-")
        engine = Engine.load(state_dir=state)
        with open(engine.paths["capability"], "w", encoding="utf-8") as handle:
            handle.write("{not json")
        recovered = Engine.load(state_dir=state)
        self.assertTrue(recovered.manifest()["operations"])
        self.assertIn("convert", [item["id"] for item in
                                  recovered.capabilities()["operations"]])

    def test_a_job_does_not_move_the_table_s_own_stamp(self):
        """The table's recorded_at is the audit pass's, not the job's."""

        state = tempfile.mkdtemp(prefix="formats-engine-stamp-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])
                            if (row.get("muxer"), row.get("intent")) != ("flac", "audio")]
        audit["recorded_at"] = "2026-01-01T00:00:00+00:00"
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        fresh = Engine.load(state_dir=state)
        tmp = tempfile.mkdtemp(prefix="formats-engine-stamp-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = fresh.run({"job_id": "stamp-1", "operation": "convert",
                            "inputs": [{"kind": "media", "path": source}],
                            "options": {"intent": "audio",
                                        "target_format": "flac"},
                            "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok")
        with open(fresh.paths["audit"], "r", encoding="utf-8") as handle:
            on_disk = json.load(handle)
        self.assertEqual(on_disk["recorded_at"], "2026-01-01T00:00:00+00:00",
                         "a job moved the table's stamp")
        written = [row for row in on_disk["results"]
                   if row["muxer"] == "flac" and row["intent"] == "audio"]
        self.assertTrue(written, "the measured row was not written")
        self.assertTrue(written[0].get("measured_at"),
                        "the row this job measured carries no stamp of its own")

    def test_the_configuration_exemption_is_one_path_wide(self):
        """The exemption is by path, not by key name."""

        pattern = re.compile(r"(?:^|[\s\"'(\[])(/opt/|/home/|/Users/|/var/|"
                             r"/workspace/|[A-Za-z]:\\)")
        offenders = []
        walk = shipped_path_walker(pattern, offenders)
        walk({"build": {"configuration": "--prefix=/opt/machine"}}, "$", "doc")
        self.assertEqual(offenders, [], "the build configuration is exempt")
        walk({"note": {"configuration": "/opt/machine"}}, "$", "doc")
        self.assertEqual(len(offenders), 1,
                         "a field merely called configuration inherited the "
                         "exemption")
        walk({"configuration": "/opt/machine"}, "$", "doc")
        self.assertEqual(len(offenders), 2, "a root configuration is exempt")

    def test_the_capability_answer_carries_no_clock(self):
        """A leaf named generated_at is refused by name, so it must not exist.

        The stability check compares two calls milliseconds apart and cannot
        tell a constant record from a slow clock, so the rule is by name. The
        measurement's time lives in the audit table and in each envelope's
        measured_at, which dates the number it sits on.
        """

        answer = load_engine().capabilities()

        def leaves(node, path="$"):
            if isinstance(node, dict):
                for key, value in node.items():
                    yield path + "." + key
                    yield from leaves(value, path + "." + key)
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    yield from leaves(value, path + "[%d]" % index)

        named = [path for path in leaves(answer)
                 if path.rsplit(".", 1)[-1] in ("generated_at", "probed_at")]
        self.assertEqual(named, [], "the capability answer carries a clock")
        self.assertNotIn("generated_at", answer)
        self.assertIn("measured_at", answer["costs"][0]["cost"],
                      "the envelope lost the date of the number it carries")

    def test_every_document_declares_contract_14(self):
        engine = load_engine()
        self.assertEqual(contract.CONTRACT_VERSION, "1.5")
        self.assertEqual(engine.manifest()["contract_version"], "1.5")
        self.assertEqual(engine.capabilities()["contract_version"], "1.5")
        tmp = tempfile.mkdtemp(prefix="formats-engine-14-")
        result = engine.run({"job_id": "c14-1", "operation": "probe",
                             "inputs": [{"kind": "media",
                                         "path": os.path.join(tmp, "no.wav")}]})
        self.assertEqual(result["contract_version"], "1.5")


class VerificationStatementTests(unittest.TestCase):
    def test_the_manifest_says_what_verified_does_not_establish(self):
        manifest = load_engine().manifest()
        listed = manifest["does_not_establish"]
        self.assertTrue(listed, "does_not_establish is empty")
        self.assertTrue(all(isinstance(item, str) and item.strip()
                            for item in listed))
        for key in contract.CHECK_KEYS:
            self.assertIn(key, manifest["verification_rule"],
                          "verification_rule and outputs[].checks have drifted")


class StateLocationTests(unittest.TestCase):
    """c08 and c13: the app's state directory, and nothing beside the code."""

    def test_no_state_location_refuses_with_a_named_error(self):
        with self.assertRaises(Exception) as caught:
            Engine.load()
        self.assertIn("no_state_location", str(caught.exception))

    def test_constructing_with_nothing_refuses_too(self):
        with self.assertRaises(Exception) as caught:
            Engine()
        self.assertIn("no_state_location", str(caught.exception))

    def test_a_fresh_state_directory_is_seeded_and_used(self):
        state = tempfile.mkdtemp(prefix="formats-engine-fresh-")
        engine = Engine.load(state_dir=state)
        capabilities = engine.capabilities()
        files = capabilities["state"]["files"]
        self.assertEqual(capabilities["state"]["store"], os.path.abspath(state))
        for name, path in files.items():
            self.assertTrue(os.path.isabs(path), name)
            self.assertTrue(path.startswith(os.path.abspath(state)), name)
            self.assertTrue(os.path.exists(path), name)
        self.assertTrue(capabilities["costs"])

    def test_nothing_is_written_beside_the_code(self):
        state = tempfile.mkdtemp(prefix="formats-engine-fresh-")
        data = os.path.join(os.path.dirname(__file__), "..", "data")
        before = sorted(os.listdir(data))
        Engine.load(state_dir=state)
        self.assertEqual(before, sorted(os.listdir(data)))

    def test_every_sample_ref_is_one_of_the_two_forms(self):
        engine = load_engine()
        refs = [envelope.get("sample_ref")
                for document in (engine.manifest(), engine.capabilities())
                for _, envelope in walk(document)
                if isinstance(envelope, dict) and envelope.get("basis") == "measured"]
        self.assertTrue(refs)
        for ref in refs:
            self.assertTrue(ref and (ref.startswith("file:") or ref.startswith("state:")),
                            ref)

    def test_a_file_ref_resolves_to_a_record_with_its_evidence(self):
        engine = load_engine()
        path = os.path.join(os.path.dirname(__file__), "..", "measurements.json")
        with open(path, encoding="utf-8") as handle:
            measurements = json.load(handle)
        seen = 0
        for _, envelope in walk(engine.capabilities()):
            if not isinstance(envelope, dict) or envelope.get("basis") != "measured":
                continue
            ref = envelope["sample_ref"]
            if not ref.startswith("file:"):
                continue
            seen += 1
            pointer = ref.split("#", 1)[1]
            node = measurements
            for part in pointer.split("."):
                node = node[part]
            record = node
            for key in ("recorded_at", "evidence", "how_to_reproduce"):
                self.assertTrue(record.get(key), f"{ref} has no {key}")
        self.assertTrue(seen)

    def test_a_run_leaves_a_dated_row_in_the_store(self):
        engine = load_engine()
        tmp = tempfile.mkdtemp(prefix="formats-engine-runrow-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = engine.run({"job_id": "row-1", "operation": "convert",
                             "inputs": [{"kind": "media", "path": source}],
                             "options": {"intent": "audio", "target_format": "mp3"},
                             "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["metrics"]["wall_clock_seconds"]["sample_ref"],
                         "state:records.row-1")
        with open(os.path.join(STATE_DIR, "formats-engine", "measurements.json"),
                  encoding="utf-8") as handle:
            records = json.load(handle)["records"]
        self.assertIn("row-1", records)
        self.assertTrue(records["row-1"]["at"])


class NonAsciiMetadataTests(unittest.TestCase):
    """The locale must not decide whether a conversion works.

    FFmpeg writes UTF-8 to stderr. Decoding it with the process locale raises
    on a byte the locale cannot map - 0x81 under cp1252 - and stderr is read
    on every successful run, so this is the main path, not an error path.
    """

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-arabic-")

    def test_a_file_with_an_arabic_title_converts_and_verifies(self):
        source = os.path.join(self.tmp, "in.mp3")
        title = "\u0623\u063a\u0646\u064a\u0629 \u0627\u0644\u0635\u0628\u0627\u062d"
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=2",
                        "-metadata", "title=" + title, source], check=True)
        with open(source, "rb") as handle:
            raw = handle.read()
        self.assertTrue(any(byte > 0x7F for byte in raw),
                        "the source has no non-ASCII byte to trip a locale")
        out = tempfile.mkdtemp(prefix="formats-engine-arabic-out-")
        result = self.engine.run({
            "job_id": "arabic-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": source}],
            "options": {"intent": "audio", "target_format": "flac"},
            "outputs_dir": out,
        })
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertTrue(result["outputs"][0]["verified"])


class MeasurementRecordTests(unittest.TestCase):
    """Bookkeeping must not fail a conversion, lose a row, or grow forever."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="formats-engine-store-")
        self.engine = Engine.load(state_dir=self.state)
        self.out = tempfile.mkdtemp(prefix="formats-engine-store-out-")
        self.source = os.path.join(self.out, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        self.source], check=True)
        self.paths = self.engine.paths

    def _run(self, job_id, out_dir):
        return self.engine.run({
            "job_id": job_id, "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "flac"},
            "outputs_dir": out_dir,
        })

    def test_concurrent_runs_keep_every_row(self):
        errors = []

        def call(index):
            out = os.path.join(self.out, "t%d" % index)
            os.makedirs(out, exist_ok=True)
            try:
                self._run("par-%02d" % index, out)
            except BaseException as exc:      # noqa: BLE001
                errors.append(repr(exc))

        threads = [threading.Thread(target=call, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        with open(self.paths["measurements"], encoding="utf-8") as handle:
            records = json.load(handle)["records"]
        kept = [key for key in records if key.startswith("par-")]
        self.assertEqual(len(kept), 8, sorted(records))

    def test_an_unwritable_store_does_not_fail_the_conversion(self):
        directory = os.path.dirname(self.paths["measurements"])
        os.chmod(directory, 0o555)
        try:
            result = self._run("readonly-1", self.out)
        finally:
            os.chmod(directory, 0o755)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(os.path.exists(result["outputs"][0]["path"]))

    def test_the_store_is_capped(self):
        payload = {"schema": "formats-engine/measurements/1", "records": {}}
        for index in range(501):
            payload["records"]["old-%04d" % index] = {
                "at": "2026-01-01T00:00:%02d+00:00" % (index % 60)}
        with open(self.paths["measurements"], "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        self._run("cap-1", self.out)
        with open(self.paths["measurements"], encoding="utf-8") as handle:
            records = json.load(handle)["records"]
        self.assertLessEqual(len(records), 500, len(records))
        self.assertIn("cap-1", records)

    def test_a_stored_row_names_the_file_without_its_full_path(self):
        self._run("path-1", self.out)
        with open(self.paths["measurements"], encoding="utf-8") as handle:
            row = json.load(handle)["records"]["path-1"]
        self.assertNotIn(os.sep, row["target"], row["target"])
        self.assertFalse(os.path.isabs(row["target"]))

class ToleranceTests(unittest.TestCase):
    """A tolerance of zero claims more than the data does."""

    def test_the_tolerance_is_never_zero(self):
        envelope = contract._tolerance([0.015, 0.015, 0.015], "s", None,
                                       "three runs", "audit rows")
        self.assertGreater(envelope["value"], 0)
        self.assertAlmostEqual(envelope["value"], 0.0075, places=6)
        self.assertIn("half the median", envelope["derived_from"])

    def test_a_wider_spread_wins_over_the_floor(self):
        envelope = contract._tolerance([0.010, 0.020, 0.030], "s", None,
                                       "three runs", "audit rows")
        self.assertAlmostEqual(envelope["value"], 0.01, places=6)

    def test_a_zero_width_cost_is_unknown(self):
        state = contract._cost_state({
            "cost": {"value": 0.015, "unit": "s",
                     "range": {"low": 0.015, "high": 0.015}, "expires_at": None},
            "tolerance": {"value": 0.0},
            "samples": {"value": 3},
        })
        self.assertEqual(state["cost_state"], "unknown")
        self.assertFalse(state["usable"])
        self.assertIn("zero", state["note"])


class TargetFormatTests(unittest.TestCase):
    """A format is an extension, not a path."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-format-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def test_a_traversal_is_refused_by_name_and_writes_nothing(self):
        out = tempfile.mkdtemp(prefix="formats-engine-format-out-")
        outside = os.path.join(os.path.dirname(out), "important.mp4")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("do not touch")
        result = self.engine.run({
            "job_id": "traversal-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio",
                        "target_format": "../../important.mp4"},
            "outputs_dir": out,
        })
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "bad_job")
        self.assertIn("bare extension", result["errors"][0]["detail"])
        with open(outside, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "do not touch")


class ForeignTableShapeTests(unittest.TestCase):
    """A build whose table is foreign publishes the pairs, not the numbers."""

    @classmethod
    def setUpClass(cls):
        state = tempfile.mkdtemp(prefix="formats-engine-foreign-shape-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        cls.caps = Engine.load(state_dir=state).capabilities()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-foreign-shape-src-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)
        cls.video_source = os.path.join(cls.tmp, "in.mp4")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i",
                        "testsrc=duration=1:size=64x64:rate=5",
                        "-c:v", "mpeg4", cls.video_source], check=True)

    def test_the_rows_name_what_this_build_can_produce(self):
        rows = self.caps["costs"]
        self.assertGreater(len(rows), 1,
                           "a foreign build published no declared pairs")
        self.assertGreater(len({row["format"] for row in rows}), 1,
                           "the rows collapsed to one format")
        for row in rows:
            self.assertEqual(row["operation"], "convert")
            self.assertIsInstance(row["format"], str)
            self.assertIn(row["intent"], ("audio", "video", "subtitle"))
            self.assertIsInstance(row["codecs"], dict)
            self.assertEqual(row["cost_state"], "not_measured_here")

    def test_a_measured_variant_does_not_delete_its_siblings(self):
        """The same defect one level down, in a format the wav test cannot see.

        The test above converts to wav, which declares one variant, so a key of
        (format, intent) satisfies it. mxf declares three - video with
        mpeg2video and pcm, audio with pcm, and video with dnxhd - and with that
        key a conversion to mxf/video deletes the dnxhd declaration, which is a
        verified capability. Which format a test uses decides what it can see.
        """

        state = tempfile.mkdtemp(prefix="formats-engine-variant-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        foreign = Engine.load(state_dir=state)

        def variants():
            return {(row["intent"], tuple(sorted((row["codecs"] or {}).items())))
                    for row in foreign.capabilities()["costs"]
                    if row["format"] == "mxf"}

        before = variants()
        self.assertIn(("video", (("video", "dnxhd"),)), before,
                      "the shipped table does not declare the mxf dnxhd variant, "
                      "so this test is not about the defect")
        result = foreign.run({
            "job_id": "variant-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.video_source}],
            "options": {"intent": "video", "target_format": "mxf"},
            "outputs_dir": tempfile.mkdtemp(prefix="formats-engine-variant-out-"),
        })
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        after = variants()
        self.assertEqual(after, before,
                         "a measured variant deleted its siblings: the mxf "
                         "declarations changed when one of them was measured")

    def test_one_conversion_does_not_delete_the_other_declarations(self):
        """The defect: a used table lost the 128 pairs it had not measured.

        A foreign build publishes one row per declared pair. The moment it
        measures one of them, the measured row must JOIN the declarations, not
        replace them - otherwise a single conversion erases what the build can
        still produce, and nothing in the document says the other 128 exist.
        """

        state = tempfile.mkdtemp(prefix="formats-engine-merge-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        foreign = Engine.load(state_dir=state)
        before = foreign.capabilities()["costs"]
        result = foreign.run({
            "job_id": "merge-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "wav"},
            "outputs_dir": tempfile.mkdtemp(prefix="formats-engine-merge-out-"),
        })
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        after = foreign.capabilities()["costs"]
        self.assertEqual(len(after), len(before),
                         "one conversion deleted the pairs this build has not "
                         "measured yet")
        measured = [row for row in after if row["cost"] is not None]
        self.assertEqual(len(measured), 1,
                         f"{len(measured)} rows carry a cost after one job")
        self.assertEqual(len({row["format"] for row in after}),
                         len({row["format"] for row in before}),
                         "the formats this build can produce collapsed after "
                         "one conversion")
        self.assertEqual(
            sum(1 for row in after if row["cost_state"] == "not_measured_here"),
            len(after) - 1,
            "a row that measured nothing is not named as unmeasured")

    def test_only_the_measurements_are_empty_and_each_is_explained(self):
        row = self.caps["costs"][0]
        self.assertIsNone(row["cost"])
        self.assertIsNone(row["tolerance"])
        self.assertIsNone(row["samples"])
        self.assertEqual(row["secondary_costs"], [],
                         "an unmeasured row carried another machine's "
                         "measurements")
        fields = {entry["field"] for entry in self.caps["not_applicable"]}
        for name in ("costs[].cost", "costs[].tolerance", "costs[].samples"):
            self.assertIn(name, fields,
                          f"{name} is null on every row and nothing explains it")


class FailedOnDemandTests(unittest.TestCase):
    """A pair this build cannot do is measured once, then named for what it is."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-failed-on-demand-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def _job(self, job_id):
        return {"job_id": job_id, "operation": "convert",
                "inputs": [{"kind": "media", "path": self.source}],
                "options": {"intent": "audio", "target_format": "a64"},
                "outputs_dir": tempfile.mkdtemp(prefix="formats-engine-a64-out-")}

    def test_a_measurement_that_failed_is_named_and_not_repeated(self):
        with mock.patch("formats_engine.api.run_audit",
                        wraps=api.run_audit) as measured:
            first = self.engine.run(self._job("a64-1"))
            self.assertEqual(first["status"], "failed")
            self.assertEqual(first["errors"][0]["code"], "audit_failed",
                             "a measurement that ran and failed was reported as "
                             "one that never happened")
            self.assertIn("measured this pair", first["errors"][0]["detail"])
            measured_once = measured.call_count
            self.assertGreater(measured_once, 0,
                               "the on-demand path did not measure at all")
            second = self.engine.run(self._job("a64-2"))
            self.assertEqual(second["status"], "failed")
            self.assertEqual(second["errors"][0]["code"], "audit_failed")
            self.assertEqual(measured.call_count, measured_once,
                             "the same failing pair was measured again: the work "
                             "repeats forever and the answer never changes")


class ConcurrentTableWriteTests(unittest.TestCase):
    """A consumer holding the table open must not fail a conversion.

    On Windows a replace fails with a sharing violation while another process
    holds the destination open, and a reader that opens the table while a job
    writes it is ordinary. Injected here rather than reproduced, because Linux
    replaces an open file happily - a test that waits for the platform to
    produce the error would pass everywhere the defect does not exist.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-share-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def _foreign_engine(self):
        state = tempfile.mkdtemp(prefix="formats-engine-share-state-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        return Engine.load(state_dir=state)

    def _run(self, engine, job_id):
        return engine.run({
            "job_id": job_id, "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "mp3"},
            "outputs_dir": tempfile.mkdtemp(prefix="formats-engine-share-out-"),
        })

    def test_one_sharing_violation_is_waited_out(self):
        engine = self._foreign_engine()
        real = os.replace
        seen = {"held": 0}

        def flaky(source, destination):
            if str(destination).endswith("audit.json"):
                seen["held"] += 1
                if seen["held"] == 1:
                    raise PermissionError(13, "held by another process")
            return real(source, destination)

        with mock.patch("formats_engine.audit.os.replace", flaky):
            result = self._run(engine, "share-1")
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        self.assertEqual(seen["held"], 2,
                         "the replace was not retried after a sharing violation")

    def test_a_table_that_never_lands_still_returns_the_output(self):
        engine = self._foreign_engine()
        real = os.replace

        def held(source, destination):
            if str(destination).endswith("audit.json"):
                raise PermissionError(13, "held by another process")
            return real(source, destination)

        with mock.patch("formats_engine.audit.os.replace", held):
            result = self._run(engine, "share-2")
        self.assertEqual(result["status"], "ok",
                         "a table that could not be written failed the "
                         "conversion the person asked for")
        self.assertTrue(result.get("outputs"), "the output was not delivered")
        self.assertTrue(any("could not be written" in line
                            for line in result.get("warnings") or []),
                        "the failed write was swallowed without a word")


class PassCountTests(unittest.TestCase):
    """The merged table says how many passes it is the merge of."""

    def test_the_merged_table_names_its_pass_count(self):
        from formats_engine import report as report_module

        workdir = tempfile.mkdtemp(prefix="formats-engine-passes-")
        paths = []
        for index in (1, 2):
            row = {"muxer": "wav", "intent": "audio", "status": "verified",
                   "extension": "wav", "codecs": {"audio": "pcm_s16le"},
                   "params": {}, "output_bytes": 100 + index,
                   "elapsed_s": 0.01 * index, "wall_s": 0.4,
                   "samples_s": [0.01 * index], "samples_bytes": [100 + index],
                   "readback": "decoded", "detail": "", "attempts": 1,
                   "identified": [], "declared": True, "headerless": False,
                   "measured_by": "code", "measured_on": "build"}
            payload = {"schema": "formats-engine/audit/2",
                       "recorded_at": f"2026-12-26T1{index}:00:00+00:00",
                       "build": {"identity": "build"}, "results": [row]}
            path = os.path.join(workdir, f"pass-{index}.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
            paths.append(path)
        merged = report_module.merge_runs(paths)
        self.assertEqual(merged.get("passes"), 2,
                         "the merged table does not say how many passes it is "
                         "the merge of, so a claim about three spaced passes is "
                         "a sentence and not something the artefact carries")

    def test_the_shipped_table_carries_one(self):
        with open(os.path.join(PACKAGE_DIR, "..", "data", "audit.json"),
                  encoding="utf-8") as handle:
            audit = json.load(handle)
        self.assertGreaterEqual(audit.get("passes", 0), 1,
                                "the shipped table does not say how many passes "
                                "it was merged from")


class RowWallClockTests(unittest.TestCase):
    """A row records what it cost in wall clock, not only inside its attempts."""

    def test_a_row_carries_the_wall_time_of_its_own_check(self):
        from formats_engine import audit as audit_module

        engine = load_engine()
        workdir = tempfile.mkdtemp(prefix="formats-engine-wall-")
        rows = audit_module.run_audit(engine.catalog, workdir,
                                      intents=("audio",), only="wav")
        self.assertTrue(rows, "the audit produced no row to judge")
        for row in rows:
            record = row.as_dict()
            self.assertIn("wall_s", record)
            self.assertGreater(record["wall_s"], 0.0,
                               "a row took no wall clock at all")
            self.assertGreaterEqual(
                record["wall_s"], record["elapsed_s"],
                "the whole check cannot be shorter than the time inside its "
                "attempts")


class LiveFlagTests(unittest.TestCase):
    """`live` reports a live refresh, and this engine never performs one.

    live-rule.md: `live` declares where the volatile facts in an answer come
    from, and it is not a mode of the engine. This engine declares no volatile
    facts (`live_volatile` is empty), so the flag has nothing to be true about.
    It answered true when the table matched the build, which made a contract
    field mean two things; routing reads that fact from `rows_are_local`.
    """

    def test_the_answer_says_live_is_false(self):
        engine = load_engine()
        self.assertIs(engine.capabilities()["live"], False)
        self.assertIs(engine.capabilities(live=True)["live"], False)
        self.assertIs(engine.capabilities(live=False)["live"], False)

    def test_asking_for_live_changes_nothing(self):
        engine = load_engine()
        self.assertEqual(
            json.dumps(engine.capabilities(live=False), sort_keys=True),
            json.dumps(engine.capabilities(live=True), sort_keys=True),
            "live changed the answer while live_volatile is empty")

    def test_a_blocked_network_changes_nothing(self):
        """The gate blocks the network and then asks for a live answer.

        An engine that opens no socket cannot observe the block, so the only
        way to answer that leg honestly is not to claim live at all.
        """

        engine = load_engine()
        before = json.dumps(engine.capabilities(live=False), sort_keys=True)
        saved = (socket.socket.connect, socket.create_connection,
                 socket.getaddrinfo)

        def refuse(*args, **kwargs):
            raise OSError("network disabled by this test")

        socket.socket.connect = refuse
        socket.create_connection = refuse
        socket.getaddrinfo = refuse
        try:
            blocked = engine.capabilities(live=True)
        finally:
            (socket.socket.connect, socket.create_connection,
             socket.getaddrinfo) = saved
        self.assertIs(blocked["live"], False,
                      "with no network the answer claimed a live refresh")
        self.assertEqual(json.dumps(blocked, sort_keys=True), before,
                         "blocking the network changed the answer")


class NullCoverageTests(unittest.TestCase):
    """Every null the capability answer publishes is explained in that answer.

    Conformance check c04 refuses a null with no `not_applicable` entry, and the
    entries here were written by hand while the document grew, so the rule is
    checked rather than trusted. An entry for a parent path covers its children,
    and `name[i]` and `name[]` name the same field.
    """

    @staticmethod
    def _nulls(node, path="$"):
        """Nulls a reader can trip over, stopping at an envelope.

        An envelope's own members are data about the number beside them, not
        fields of the document: `derived_from` is null on a measured number and
        `sample_ref` is null on one that is not measured. The gate stops the walk
        there and so does this.
        """

        if isinstance(node, dict) and "value" in node and "basis" in node:
            return []
        found = []
        if isinstance(node, dict):
            for key, value in node.items():
                found.extend(NullCoverageTests._nulls(value, f"{path}.{key}"))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                found.extend(NullCoverageTests._nulls(value, f"{path}[{index}]"))
        elif node is None:
            found.append(path)
        return found

    @staticmethod
    def _shape(path):
        return re.sub(r"\[\d+\]", "[]", path).lstrip("$").lstrip(".")

    def test_every_null_in_the_answer_has_an_entry(self):
        caps = load_engine().capabilities()
        entries = [self._shape(entry["field"])
                   for entry in caps["not_applicable"]]
        unexplained = []
        for path in self._nulls(caps):
            shape = self._shape(path)
            if not any(shape == entry or shape.startswith(entry + ".")
                       for entry in entries):
                unexplained.append(path)
        self.assertEqual(unexplained, [],
                         "a null with no not_applicable entry")

    def test_a_foreign_table_answer_explains_every_null(self):
        """The author's machine is the one that hides this class of defect.

        A build whose table came from another machine publishes no costs and
        one not_measured_here entry instead, so the answer has a different set
        of nulls. A check that only ever sees a local table cannot see them.
        """

        state = tempfile.mkdtemp(prefix="formats-engine-null-foreign-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        foreign = Engine.load(state_dir=state)
        caps = foreign.capabilities()
        self.assertFalse(caps["live"])
        self.assertEqual(caps["costs"][0]["cost_state"], "not_measured_here")
        entries = [self._shape(entry["field"])
                   for entry in caps["not_applicable"]]
        unexplained = []
        for path in self._nulls(caps):
            shape = self._shape(path)
            if not any(shape == entry or shape.startswith(entry + ".")
                       for entry in entries):
                unexplained.append(path)
        self.assertEqual(unexplained, [],
                         "a foreign table's answer carries a null with no entry")

    def test_every_entry_names_a_field_that_is_null(self):
        """An entry for a field that applies is a claim pointing at nothing."""

        caps = load_engine().capabilities()
        shapes = [self._shape(path) for path in self._nulls(caps)]
        stale = [entry["field"] for entry in caps["not_applicable"]
                 if not any(shape == self._shape(entry["field"])
                            or shape.startswith(self._shape(entry["field"]) + ".")
                            for shape in shapes)]
        self.assertEqual(stale, [],
                         "an entry names a field that is not null: it either "
                         "applies, or it is a scope declaration")


class DestinationClaimTests(unittest.TestCase):
    """Two jobs onto one output path: one wins, one is told why."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-claim-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=2",
                        cls.source], check=True)

    def test_a_second_job_on_one_destination_is_refused(self):
        target = os.path.join(self.tmp, "shared.flac")
        self.assertIsNotNone(api._reserve(target))
        result = self.engine.run({
            "job_id": "claim-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_path": target},
            "outputs_dir": self.tmp,
        })
        api._release(target + ".lock")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "destination_busy")

    def test_the_claim_is_released_after_a_good_run(self):
        target = os.path.join(self.tmp, "released.flac")
        result = self.engine.run({
            "job_id": "claim-2", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_path": target},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "ok")
        self.assertFalse(os.path.exists(target + ".lock"))


class DamagedOutputTests(unittest.TestCase):
    """A damaged output is not verified, and it does not replace a good file."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-damaged-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def _run_with_probe(self, status):
        out = tempfile.mkdtemp(prefix="formats-engine-damaged-out-")
        target = os.path.join(out, "in.flac")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("a good previous file")
        real = api.probe_file

        def damaged(path, *args, **kwargs):
            info = real(path, *args, **kwargs)
            if ".part-" in str(path):
                # MediaInfo is frozen: replace it rather than mutate it.
                import dataclasses
                info = dataclasses.replace(info, status=status,
                                           detail="forced " + status)
            return info

        api.probe_file = damaged
        try:
            result = self.engine.run({
                "job_id": "damaged-" + status, "operation": "convert",
                "inputs": [{"kind": "media", "path": self.source}],
                "options": {"intent": "audio", "target_format": "flac"},
                "outputs_dir": out,
            })
        finally:
            api.probe_file = real
        with open(target, encoding="utf-8") as handle:
            kept = handle.read()
        return result, kept

    def test_each_damaged_status_fails_and_keeps_the_previous_file(self):
        for status in ("damaged", "empty_file", "unreadable", "probe_failed"):
            with self.subTest(status=status):
                result, kept = self._run_with_probe(status)
                self.assertEqual(result["status"], "failed", status)
                self.assertEqual(kept, "a good previous file",
                                 "a %s output replaced a good file" % status)

    def test_a_failed_readback_leaves_nothing_and_adds_no_row(self):
        """The reviewer's three assertions, on one damaged readback."""

        out = tempfile.mkdtemp(prefix="formats-engine-norow-")
        target = os.path.join(out, "in.flac")
        store = self.engine.paths["measurements"]
        with open(store, encoding="utf-8") as handle:
            before = set(json.load(handle)["records"])
        real = api.probe_file

        def unreadable(path, *args, **kwargs):
            info = real(path, *args, **kwargs)
            if ".part-" in str(path):
                import dataclasses
                info = dataclasses.replace(info, status="unreadable",
                                           detail="forced unreadable")
            return info

        api.probe_file = unreadable
        try:
            result = self.engine.run({
                "job_id": "no-row-1", "operation": "convert",
                "inputs": [{"kind": "media", "path": self.source}],
                "options": {"intent": "audio", "target_format": "flac"},
                "outputs_dir": out,
            })
        finally:
            api.probe_file = real
        self.assertEqual(result["status"], "failed")
        self.assertFalse(os.path.exists(target),
                         "a damaged file was left under the final name")
        self.assertEqual([name for name in os.listdir(out) if ".part-" in name],
                         [], "a damaged part file was left behind")
        with open(store, encoding="utf-8") as handle:
            after = set(json.load(handle)["records"])
        self.assertEqual(after - before, set(),
                         "a failed readback added a measurement row")

    def test_a_cancelled_run_leaves_nothing_under_the_final_name(self):
        """The cancelled-path twin of the three assertions above."""

        out = tempfile.mkdtemp(prefix="formats-engine-cancel-norow-")
        target = os.path.join(out, "in.flac")
        result = self.engine.run(
            {"job_id": "cancel-norow-1", "operation": "convert",
             "inputs": [{"kind": "media", "path": self.source}],
             "options": {"intent": "audio", "target_format": "flac"},
             "outputs_dir": out},
            cancel=lambda: True, timeout=1.0,
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertFalse(os.path.exists(target))
        self.assertEqual([name for name in os.listdir(out) if ".part-" in name], [])

    def test_a_good_output_carries_its_five_checks(self):
        out = tempfile.mkdtemp(prefix="formats-engine-checks-")
        result = self.engine.run({
            "job_id": "checks-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "flac"},
            "outputs_dir": out,
        })
        self.assertEqual(result["status"], "ok")
        checks = result["outputs"][0]["checks"]
        self.assertEqual(tuple(checks), contract.CHECK_KEYS)
        self.assertTrue(all(checks.values()))
        self.assertTrue(result["outputs"][0]["verified"])


class PartialReportTests(unittest.TestCase):
    """A file that could not be deleted is named in the result."""

    def test_a_failed_delete_is_reported(self):
        if os.name == "nt":
            self.skipTest("a read-only directory does not block removal here")
        result = {"errors": []}
        tmp = tempfile.mkdtemp(prefix="formats-engine-partial-")
        path = os.path.join(tmp, "left.behind")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("x")
        os.chmod(tmp, 0o555)
        try:
            api._remove_partial(path, result)
        finally:
            os.chmod(tmp, 0o755)
        codes = [item["code"] for item in result["errors"]]
        self.assertIn(api.ERROR_PARTIAL_LEFT, codes)
        self.assertIn("left.behind", result["errors"][0]["detail"])

    def test_the_part_name_is_unique_per_job(self):
        self.assertIn("part-", api._part_name("out.flac", "job-1"))
        self.assertNotEqual(api._part_name("out.flac", "job-1"),
                            api._part_name("out.flac", "job-2"))
        self.assertTrue(api._part_name("out.flac", "job-1").endswith(".flac"))


class CancellationBoundTests(unittest.TestCase):
    """A cancelled run returns inside its stated bound, with a dead process."""

    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-cancel-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)

    def test_a_process_that_ignores_terminate_is_killed_inside_the_bound(self):
        """The bound is real: 8 s of ignoring SIGTERM still returns in 5 s."""

        script = os.path.join(self.tmp, "stubborn.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(
                "import signal, time\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "time.sleep(8)\n"
            )
        process = subprocess.Popen([sys.executable, script])
        time.sleep(0.4)  # let the child install its handler
        bound = contract.CANCEL_GRACE_SECONDS
        started = time.monotonic()
        api._stop(process)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, bound + 1.5,
                        f"stopping took {elapsed:.1f}s, bound is {bound}s")
        # On Windows terminate is TerminateProcess, which a child cannot
        # ignore: there is no graceful phase, so the stop is immediate and the
        # bound is satisfied trivially. The bound is an upper bound.
        if os.name != "nt":
            self.assertGreaterEqual(elapsed, bound - 0.5,
                                    "the stop did not wait for the grace at all")
        self.assertIsNotNone(process.poll(), "the process was left running")

    def test_the_cancel_branch_stops_the_process_through_the_bound(self):
        """A cancelled run goes through _stop, not through a bare terminate."""

        target = os.path.join(self.tmp, "cancel-bound.flac")
        stop = threading.Event()

        def on_progress(_event):
            stop.set()

        with mock.patch.object(api, "_stop", wraps=api._stop) as stopper:
            result = self.engine.run(
                {"job_id": "cancel-2", "operation": "convert",
                 "inputs": [{"kind": "media", "path": self.source}],
                 "options": {"intent": "audio", "target_format": "flac"},
                 "outputs_dir": self.tmp},
                progress=on_progress, cancel=stop,
            )
        self.assertEqual(result["status"], "cancelled")
        self.assertTrue(stopper.called, "cancellation did not go through _stop")
        self.assertFalse(os.path.exists(target))

    def test_a_silent_child_is_cancelled(self):
        """No progress line is exactly when a person presses Cancel.

        The body runs under its own watchdog: with the defect back it hangs
        rather than failing an assertion, and a verdict that arrives with the
        job timeout is a test that gets skipped for being slow.
        """

        outcome = {}

        def body():
            try:
                outcome["value"] = self._silent_child()
            except BaseException as exc:      # noqa: BLE001
                outcome["error"] = exc

        worker = threading.Thread(target=body, daemon=True)
        worker.start()
        worker.join(timeout=15.0)
        self.assertFalse(worker.is_alive(),
                         "cancelling a silent child did not return within 15 s")
        if "error" in outcome:
            raise outcome["error"]
        result, elapsed, target = outcome["value"]
        self.assertEqual(result["status"], "cancelled")
        self.assertLess(elapsed, 8.0, "a silent child was not stopped")
        self.assertFalse(os.path.exists(target))

    def _silent_child(self):
        tmp = tempfile.mkdtemp(prefix="formats-engine-silent-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=3",
                        source], check=True)
        target = os.path.join(tmp, "silent.flac")
        started = time.monotonic()
        result = self.engine.run(
            {"job_id": "silent-1", "operation": "convert",
             "inputs": [{"kind": "media", "path": source}],
             "options": {"intent": "audio", "target_format": "flac"},
             "outputs_dir": tmp},
            cancel=lambda: True, timeout=1.0,
        )
        elapsed = time.monotonic() - started
        return result, elapsed, target

    def test_the_stated_bound_is_the_one_the_code_uses(self):
        envelope = self.engine.capabilities()["cancellation"]["worst_case_ms"]
        self.assertEqual(envelope["value"], int(contract.CANCEL_GRACE_SECONDS * 1000))
        self.assertIn("kills", envelope["derived_from"])


class RegisteredExemptionTests(unittest.TestCase):
    """Only the registered paths may carry a schema of their own."""

    def test_a_foreign_schema_off_the_registered_list_is_a_problem(self):
        document = {
            "routing": {"schema": "other/1", "bare": 7},
        }
        problems = []
        list(walk(document, problems=problems))
        self.assertTrue(problems, "an unregistered schema was trusted")
        self.assertIn("other/1", problems[0])

    def test_a_registered_path_is_validated_by_its_own_schema(self):
        engine = load_engine()
        tmp = tempfile.mkdtemp(prefix="formats-engine-exempt-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = engine.run({"job_id": "exempt-1", "operation": "probe",
                             "inputs": [{"kind": "media", "path": source}]})
        problems = []
        walked = list(walk(result, problems=problems))
        self.assertEqual(problems, [])
        # The decision is validated as one registered document, not walked
        # field by field.
        self.assertFalse([path for path, _ in walked
                          if path.startswith("report.decision.")])

    def test_the_registered_schema_is_validated_not_trusted(self):
        """A registered path with a broken document is still a failure."""

        engine = load_engine()
        tmp = tempfile.mkdtemp(prefix="formats-engine-exempt-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = engine.run({"job_id": "exempt-2", "operation": "probe",
                             "inputs": [{"kind": "media", "path": source}]})
        del result["report"]["decision"]["ok"]
        problems = []
        list(walk(result, problems=problems))
        self.assertTrue(problems, "a broken registered document passed")
        self.assertIn("report.decision", problems[0])

    def test_the_registered_list_is_named_and_small(self):
        self.assertEqual(tuple(contract.EXEMPT_PATHS), ("report.decision",))


class CostNotMeasuredTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.capabilities = cls.engine.capabilities()

    def test_every_supported_operation_is_either_measured_or_named(self):
        # "Measured" is a row that carries a cost. Since r45 `costs` also holds
        # the declared pairs this build has NOT measured, so a set built from
        # every row in it names unmeasured pairs as measured and collides with
        # costs_not_measured - a fact about this test, not about the document:
        # the two lists say different things about the same pair, one its
        # identity and one the reason it has no number.
        measured = {(entry["operation"], entry["intent"])
                    for entry in self.capabilities["costs"]
                    if entry["cost"] is not None}
        named = {(entry["operation"], entry["intent"])
                 for entry in self.capabilities["costs_not_measured"]}
        for operation in ("probe", "convert"):
            self.assertTrue(
                any(op == operation for op, _ in measured | named),
                f"{operation} is neither measured nor named as unmeasured")
        self.assertFalse(measured & named, "a row is both measured and missing")

    def test_the_probe_is_named_with_a_reason(self):
        entry = [item for item in self.capabilities["costs_not_measured"]
                 if item["operation"] == "probe"][0]
        self.assertEqual(tuple(entry), contract.COSTS_NOT_MEASURED_KEYS)
        self.assertIn("not probes", entry["reason"])


class LanguageStatementTests(unittest.TestCase):
    def test_the_languages_reason_is_about_text_not_ui_strings(self):
        manifest = load_engine().manifest()
        reasons = [item["reason"] for item in manifest["not_applicable"]
                   if item["field"] in ("languages", "accepts[0].text_languages")]
        self.assertTrue(reasons)
        for reason in reasons:
            self.assertIn("subtitle text", reason)
            self.assertIn("never interprets or translates", reason)
            self.assertNotIn("user-facing strings", reason)

    def test_the_engine_does_handle_subtitle_text(self):
        """The reason above is only true if text actually goes through."""

        engine = load_engine()
        tmp = tempfile.mkdtemp(prefix="formats-engine-text-")
        source = os.path.join(tmp, "in.srt")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:01,000\nhello\n")
        decision = engine.run({"job_id": "text-1", "operation": "probe",
                               "inputs": [{"kind": "media", "path": source}]})
        self.assertEqual(decision["status"], "ok")
        streams = decision["report"]["decision"]["input"]["streams"]
        subtitle = streams.get("subtitle") or {}
        self.assertEqual(subtitle.get("codec"), "subrip")


class SharedContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = load_engine()
        cls.tmp = tempfile.mkdtemp(prefix="contract-")
        cls.source = os.path.join(cls.tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        cls.source], check=True)
        cls.manifest = cls.engine.manifest()
        cls.capabilities = cls.engine.capabilities()

    def documents(self):
        yield "manifest", self.manifest
        yield "capabilities", self.capabilities
        yield "run", self.engine.run({
            "job_id": "shape-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "mp3"},
            "outputs_dir": self.tmp,
        })

    def test_the_documents_have_the_contract_keys(self):
        self.assertEqual(tuple(self.manifest), contract.MANIFEST_KEYS)
        self.assertEqual(tuple(self.capabilities), contract.CAPABILITY_KEYS)
        for name, document in self.documents():
            if name == "run":
                self.assertEqual(tuple(document), contract.RUN_KEYS)
        self.assertEqual(tuple(self.manifest["entry"]), contract.ENTRY_KEYS)
        self.assertEqual(tuple(self.manifest["licence"]), contract.LICENCE_KEYS)
        self.assertEqual(tuple(self.manifest["resources"]), contract.RESOURCE_KEYS)
        self.assertEqual(tuple(self.capabilities["cancellation"]),
                         contract.CANCELLATION_KEYS)

    def test_every_number_is_an_envelope(self):
        for name, document in self.documents():
            problems = []
            for path, value in walk(document, problems=problems):
                if isinstance(value, bool) or value is None:
                    continue
                if isinstance(value, (int, float)):
                    # R6: a number the reader can check against the artefact
                    # itself needs no envelope. A file size is that number.
                    if path.endswith(".size_bytes"):
                        continue
                    self.fail(f"{name}:{path} is a bare number {value!r}")
            self.assertEqual(problems, [], name)

    def check_envelope(self, envelope, path):
        self.assertIn(tuple(envelope),
                      (contract.ENVELOPE_KEYS, contract.SAMPLES_KEYS), path)
        self.assertIn(envelope["basis"], contract.BASES, path)
        self.assertTrue(envelope["unit"], path)
        self.assertTrue(envelope["sample"], path)
        self.assertTrue(envelope["source"], path)
        if envelope["basis"] in ("derived", "policy"):
            self.assertTrue(envelope["derived_from"], path)
        # A measured number says when it was measured and when it goes stale.
        # A derived one is as fresh as what it was derived from.
        if envelope["basis"] == "measured" and envelope["value"] is not None:
            self.assertTrue(envelope["measured_at"], path)
            self.assertTrue(envelope["expires_at"], path)
        self.assertEqual(tuple(envelope["range"]), contract.RANGE_KEYS, path)
        spread = envelope["range"]
        if envelope["value"] is not None:
            self.assertLessEqual(spread["low"], spread["high"], path)

    def test_every_envelope_says_what_it_is_and_when_it_expires(self):
        for name, document in self.documents():
            problems = []
            for path, envelope in walk(document, problems=problems):
                if not isinstance(envelope, dict):
                    continue
                self.check_envelope(envelope, f"{name}:{path}")
            self.assertEqual(problems, [], name)

    def test_every_null_field_is_explained(self):
        """A null is explained by the field list, or by the entry it sits in."""

        for name, document in self.documents():
            problems = []
            listed = {_plain(item["field"]) for item in document["not_applicable"]}

            def pairs(node, path="", holders=()):
                if isinstance(node, dict):
                    for key, value in node.items():
                        here = f"{path}.{key}".lstrip(".")
                        yield holders + (node,), here, value
                        yield from pairs(value, here, holders + (node,))
                elif isinstance(node, list):
                    for index, value in enumerate(node):
                        here = f"{path}[{index}]"
                        yield holders + (node,), here, value
                        yield from pairs(value, here, holders + (node,))

            for holders, path, value in pairs(document):
                if value is not None:
                    continue
                if path.split(".")[0] == "report":
                    continue
                plain = _plain(path)
                explained = any(plain == field or plain.startswith(field + ".")
                                for field in listed)
                if not explained:
                    explained = any(
                        isinstance(holder.get(key), str) and holder[key].strip()
                        for holder in holders if isinstance(holder, dict)
                        for key in ("note", "reason"))
                if not explained and holders and isinstance(holders[-1], dict):
                    envelope = holders[-1]
                    leaf = plain.rsplit(".", 1)[-1].split("[")[-1]
                    if leaf in ("sample_ref", "derived_from", "range"):
                        # Optional members: a number with no range, a number
                        # derived from a rule rather than from other numbers.
                        explained = "basis" in envelope
                    elif leaf in ("measured_at", "expires_at"):
                        # A policy number was never measured.
                        explained = envelope.get("basis") == "policy"
                self.assertTrue(explained,
                                f"{name}:{path} is null but not explained")
            self.assertEqual(problems, [], name)

    def test_not_applicable_is_true_on_every_machine(self):
        """A document-level declaration must not depend on which machine reads it."""

        for name, document in self.documents():
            fields = {item["field"] for item in document["not_applicable"]}
            for field in fields:
                self.assertFalse(
                    field.startswith("costs[].codecs"),
                    f"{name}: {field} is not true on every machine: which stream "
                    "a row carries is a fact about the row, and on a machine that "
                    "measured nothing there are no rows for it to be about")

    def test_the_probe_row_explains_its_null_intent_everywhere(self):
        """The probe is a gap in every machine's answer, so its nulls are too.

        `costs_not_measured` always carries the probe: the audit measures
        conversions and a probe writes no file, on any build. So the null
        `intent` on that row is a null on every machine, which is what makes it
        a document-level declaration rather than a fact about this table.
        """

        caps = load_engine().capabilities()
        fields = {item["field"] for item in caps["not_applicable"]}
        # the path is the probe row itself, not the wildcard: three of the four
        # costs_not_measured rows publish an intent, so a wildcard path would name
        # a null on rows that do not carry one, and the gate refuses that (c24).
        self.assertIn("costs_not_measured[0].intent", fields)
        self.assertTrue(
            [row for row in caps["costs_not_measured"]
             if row.get("intent") is None],
            "no null intent for that entry to explain")

    def test_not_applicable_entries_carry_a_reason(self):
        for name, document in self.documents():
            for item in document["not_applicable"]:
                self.assertEqual(tuple(item), contract.NOT_APPLICABLE_KEYS)
                self.assertTrue(item["reason"].strip(), item["field"])

    def test_the_manifest_entry_is_importable(self):
        module = importlib.import_module(self.manifest["entry"]["module"])
        factory = self.manifest["entry"]["factory"]
        owner, _, name = factory.partition(".")
        self.assertTrue(callable(getattr(getattr(module, owner), name)))

    def test_the_manifest_matches_the_code_it_describes(self):
        self.assertEqual(self.manifest["id"], contract.ENGINE_ID)
        self.assertEqual(self.manifest["version"], __import__("formats_engine").__version__)
        self.assertEqual([item["id"] for item in self.manifest["operations"]],
                         list(contract.OPERATIONS))
        self.assertEqual([item["id"] for item in self.capabilities["operations"]],
                         list(contract.OPERATIONS))

    def test_what_does_not_apply_is_explicit(self):
        self.assertIsNone(self.manifest["languages"])
        self.assertIsNone(self.capabilities["languages"])
        self.assertFalse(self.capabilities["streaming"])
        self.assertFalse(self.capabilities["translates"])
        self.assertFalse(self.manifest["resources"]["network"])
        # The field says what it means: this engine requires no GPU of its own.
        self.assertFalse(self.manifest["resources"]["gpu"])
        self.assertIn("languages",
                      {item["field"] for item in self.manifest["not_applicable"]})
        self.assertIn("languages",
                      {item["field"] for item in self.capabilities["not_applicable"]})

    def test_the_costs_are_measured_rows(self):
        rows = [item for item in self.capabilities["costs"]
                if item["operation"] == "convert"]
        if _table_is_this_builds(self.engine):
            self.assertGreater(len(rows), 100)
        else:
            # A foreign or mixed table publishes one row per declared pair it
            # has not measured, beside a current cost for each pair it has:
            # locality is per row, so "not fully local" does not mean "no
            # measured cost at all". The shape assertions below still apply
            # to every row, which is the part that is machine independent -
            # a row with no cost must say not_measured_here, and a row that
            # says it must carry no cost, tolerance or samples.
            self.assertGreater(len(rows), 1,
                               "a foreign table published no declared pairs")
            self.assertTrue(all(item["cost"] is not None or
                                item["cost_state"] == "not_measured_here"
                                for item in rows),
                            "a row with no cost does not say it was not "
                            "measured here")
        for item in rows:
            self.assertEqual(tuple(item), contract.COST_ROW_KEYS)
            if item["cost"] is None:
                # A row this build has not measured: its envelopes are absent
                # rather than empty, and the row says so.
                self.assertEqual(item["cost_state"], "not_measured_here")
                self.assertEqual(item["secondary_costs"], [])
                continue
            # R5: cost is one envelope whose unit names what it measures.
            self.assertEqual(tuple(item["cost"]), contract.ENVELOPE_KEYS)
            self.assertEqual(item["cost"]["unit"], "s")
            self.assertEqual(item["secondary_costs"][0]["unit"], "bytes")

    def test_a_run_reports_its_output_and_its_numbers(self):
        result = self.engine.run({
            "job_id": "run-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "mp3"},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "ok", result["errors"])
        self.assertEqual(result["job_id"], "run-1")
        output = result["outputs"][0]
        self.assertEqual(tuple(output), contract.OUTPUT_KEYS)
        self.assertTrue(output["verified"])
        self.assertGreater(output["size_bytes"], 0)
        self.assertTrue(output["readback"], "no readback sentence")
        self.assertTrue(result["routing"]["eligible"])
        self.assertIn("audit row", result["routing"]["basis"])
        self.assertEqual(tuple(result["metrics"]), contract.METRIC_KEYS)

    def test_a_refused_run_says_why_and_writes_nothing(self):
        result = self.engine.run({
            "job_id": "run-2", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "zzz"},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "unknown_target")
        self.assertEqual(result["outputs"], [])
        self.assertFalse(result["routing"]["eligible"])

    def test_a_cancelled_run_stops_and_leaves_nothing_behind(self):
        target = os.path.join(self.tmp, "cancelled.flac")
        stop = threading.Event()

        def on_progress(_event):
            stop.set()

        result = self.engine.run(
            {"job_id": "run-3", "operation": "convert",
             "inputs": [{"kind": "media", "path": self.source}],
             "options": {"intent": "audio", "target_format": "flac"},
             "outputs_dir": self.tmp},
            progress=on_progress, cancel=stop,
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["errors"][0]["code"], "cancelled")
        self.assertEqual(result["outputs"], [])
        self.assertFalse(os.path.exists(target))

    def test_a_probe_job_has_no_outputs(self):
        result = self.engine.run({
            "job_id": "run-4", "operation": "probe",
            "inputs": [{"kind": "media", "path": self.source}],
        })
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["outputs"], [])
        self.assertIsNotNone(result["metrics"]["wall_clock_seconds"]["value"])

    def test_a_job_with_no_target_is_a_failed_job_not_an_exception(self):
        # R8: nothing escapes as an exception. A malformed job comes back as a
        # failed result with a named code.
        result = self.engine.run({"operation": "convert",
                                  "inputs": [{"kind": "media",
                                              "path": self.source}]})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"][0]["code"], "bad_job")

    def test_the_run_error_vocabulary_matches_the_document(self):
        self.assertEqual(set(RUN_ERROR_CODES), documented_run_error_codes())
        found = set()
        for name in sorted(os.listdir(PACKAGE_DIR)):
            if not name.endswith(".py"):
                continue
            path = os.path.join(PACKAGE_DIR, name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Dict):
                    continue
                for key, value in zip(node.keys, node.values):
                    if (isinstance(key, ast.Constant) and key.value == "code"
                            and isinstance(value, ast.Constant)
                            and isinstance(value.value, str)):
                        found.add(value.value)
        self.assertTrue(found.issubset(set(RUN_ERROR_CODES)),
                        f"undocumented run error codes: {sorted(found)}")

    def test_an_expired_cost_is_never_reported_as_a_number(self):
        # The table says it was measured two months ago, past refresh_after.
        stale_audit = json.loads(json.dumps(self.engine.audit_payload))
        stale_audit["recorded_at"] = "2026-01-01T00:00:00+00:00"
        payload = contract.capabilities(self.engine.catalog, stale_audit)
        envelope = payload["costs"][0]["cost"]
        envelope = payload["costs"][0]["cost"]
        self.assertIsNone(envelope["range"]["low"])
        self.assertIn("costs[].cost",
                      {item["field"] for item in payload["not_applicable"]})
        self.assertTrue(payload["remeasure"]["supported"])
        self.assertGreater(payload["remeasure"]["price_ms"]["value"], 0)

    def test_re_measuring_gives_a_fresh_number_and_says_what_it_cost(self):
        fresh = self.engine.measure_cost("mp3", "audio")
        self.assertEqual(fresh["row"], "mp3/audio")
        self.assertTrue(fresh["verified"])
        envelope = fresh["cost"]
        envelope = fresh["cost"]
        self.assertIsNotNone(envelope["value"])
        self.assertIsNotNone(envelope["expires_at"])
        self.assertGreater(fresh["took_ms"]["value"], 0)

    def test_a_failed_re_measurement_writes_no_cost(self):
        fresh = self.engine.measure_cost("cavsvideo", "video")
        self.assertFalse(fresh["verified"])
        self.assertIsNone(fresh["cost"])

    def test_a_failed_run_writes_no_cost(self):
        result = self.engine.run({
            "job_id": "no-cost", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "zzz"},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["metrics"]["wall_clock_seconds"])
        self.assertIn("metrics.wall_clock_seconds",
                      {item["field"] for item in result["not_applicable"]})

    def test_a_run_states_whether_the_measured_cost_still_holds(self):
        result = self.engine.run({
            "job_id": "refresh-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": self.source}],
            "options": {"intent": "audio", "target_format": "mp3"},
            "outputs_dir": self.tmp,
        })
        self.assertEqual(result["status"], "ok", result["errors"])
        refresh = result["routing"]["refresh"]
        self.assertIn(refresh["needed"], (True, False))
        self.assertTrue(refresh["basis"])

    def test_the_tolerance_is_measured_from_the_range_not_the_point(self):
        wide = contract.measured(10, "s", None, "two runs", "test", low=8, high=12)
        # half of the width is 2 s, so 15 s is outside and 13 s is inside
        self.assertFalse(contract.outside_range(wide, 13.9))
        self.assertTrue(contract.outside_range(wide, 14.1))
        point = contract.measured(10, "s", None, "one run", "test")
        self.assertFalse(contract.outside_range(point, 10))

    def test_a_nested_document_is_validated_by_its_registered_schema(self):
        decision = self.engine.decide(self.source)
        self.assertEqual(contract.NESTED_SCHEMAS[
            "formats-engine/decision/1"](decision), [])
        broken = dict(decision, ok=False, refusal=None)
        self.assertTrue(contract.NESTED_SCHEMAS[
            "formats-engine/decision/1"](broken))

    def test_an_unregistered_nested_schema_is_a_failure(self):
        problems = []
        document = {"schema": "something-else/9", "value": 1}
        list(walk(document, problems=problems))
        self.assertTrue(problems)
        self.assertIn("off the registered list", problems[0])

    def test_the_licence_is_proprietary_and_points_at_its_file(self):
        licence = self.manifest["licence"]
        self.assertEqual(licence["id"], "proprietary")
        self.assertEqual(licence["path"], "LICENSE")
        root = os.path.dirname(PACKAGE_DIR)
        with open(os.path.join(root, licence["path"]), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("All rights reserved", text)
        self.assertIn("Aasem Emam", text)
        with open(os.path.join(root, "NOTICE.md"), encoding="utf-8") as handle:
            notice = handle.read()
        self.assertIn("FFmpeg", notice)
        self.assertIn("GPL", notice)

    def test_a_state_dir_holds_this_engines_tables_under_its_id(self):
        # Built with os.path.join, the way the engine builds it, so the test
        # holds on Windows as well as on POSIX.
        # abspath, because state_paths runs abspath itself and on Windows that
        # prefixes the current drive, so a bare "\store" would not match.
        store = os.path.abspath(os.path.join(os.sep, "store"))
        paths = contract.state_paths(store)
        self.assertEqual(paths["capability"],
                         os.path.join(store, "formats-engine", "capability.json"))
        self.assertEqual(paths["audit"],
                         os.path.join(store, "formats-engine", "audit.json"))
        state = self.capabilities["state"]
        self.assertEqual(state["key"], contract.ENGINE_ID)
        self.assertIn(contract.ENGINE_ID, state["files"]["capability"])

class MeasuredOnStampTests(unittest.TestCase):
    """Every publishable row a writer writes names the build that measured it.

    `_rows_for_this_build` attributes a row with no `measured_on` stamp to
    the build the table header names. That fallback is only safe while every
    writer stamps the rows it measures: a writer that stopped would let a
    header relabel another machine's rows as this build's, and the engine
    would publish their costs. The existing merge test compares the stamp
    before and after, which an empty stamp passes; these tests require the
    stamp to be this build's identity, at each writer.
    """

    @classmethod
    def setUpClass(cls):
        from formats_engine.ffmpeg import build_identity

        cls.binaries = locate()
        cls.catalog = live_catalog(cls.binaries)
        cls.identity = build_identity(cls.binaries)
        cls.tmp = tempfile.mkdtemp(prefix="formats-engine-stamp-")

    def test_run_audit_stamps_the_rows_it_measures(self):
        rows = run_audit(self.catalog, os.path.join(self.tmp, "audit"),
                         intents=("audio",), only="flac")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].status, VERIFIED, rows[0].detail)
        self.assertTrue(rows[0].measured_on,
                        "run_audit wrote a verified row with no measured_on; "
                        "the header fallback would attribute it to whatever "
                        "build the table it lands in names")
        self.assertEqual(rows[0].measured_on, self.identity)

    def test_write_results_and_both_merges_keep_the_stamp(self):
        from formats_engine.report import merge_runs

        rows = run_audit(self.catalog, os.path.join(self.tmp, "merge"),
                         intents=("audio",), only="flac")
        shard = os.path.join(self.tmp, "shard.json")
        payload = write_results(shard, self.catalog, rows)
        self.assertEqual(payload["build"]["identity"], self.identity)
        self.assertEqual(payload["results"][0]["measured_on"], self.identity,
                         "write_results dropped the row's measured_on")
        for name, merged in (("merge_audits", merge_audits([shard])),
                             ("merge_runs", merge_runs([shard, shard]))):
            with self.subTest(writer=name):
                kept = [row for row in merged["results"]
                        if row["status"] == VERIFIED]
                self.assertTrue(kept, f"{name} kept no verified row")
                for row in kept:
                    self.assertEqual(
                        row["measured_on"], self.identity,
                        f"{name} wrote a verified row whose measured_on is "
                        f"{row['measured_on']!r}, not this build's identity")

    def test_an_on_demand_row_is_stamped_before_it_is_written(self):
        state = tempfile.mkdtemp(prefix="formats-engine-stamp-state-")
        engine = Engine.load(state_dir=state)
        audit = dict(engine.audit_payload)
        build = dict(audit.get("build") or {})
        build["identity"] = "0000000000000000"
        audit["build"] = build
        audit["results"] = [dict(row, measured_on="0000000000000000")
                            for row in (audit.get("results") or [])
                            if (row.get("muxer"), row.get("intent"))
                            != ("flac", "audio")]
        with open(engine.paths["audit"], "w", encoding="utf-8") as handle:
            json.dump(audit, handle)
        foreign = Engine.load(state_dir=state)
        self.assertFalse(foreign.rows_are_local)
        tmp = tempfile.mkdtemp(prefix="formats-engine-stamp-out-")
        source = os.path.join(tmp, "in.wav")
        subprocess.run([locate().ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-y", "-f", "lavfi", "-i", "sine=duration=1",
                        source], check=True)
        result = foreign.run({
            "job_id": "stamp-1", "operation": "convert",
            "inputs": [{"kind": "media", "path": source}],
            "options": {"intent": "audio", "target_format": "flac"},
            "outputs_dir": tmp})
        self.assertEqual(result["status"], "ok",
                         (result.get("errors") or [{}])[0].get("detail"))
        with open(foreign.paths["audit"], encoding="utf-8") as handle:
            on_disk = json.load(handle)["results"]
        measured = [row for row in on_disk
                    if (row.get("muxer"), row.get("intent")) == ("flac", "audio")]
        self.assertEqual(len(measured), 1)
        self.assertEqual(
            measured[0].get("measured_on"), foreign.build_identity,
            "the on-demand writer wrote its row without this build's "
            "measured_on stamp, so the next launch attributes it to the "
            "foreign header instead of to this build")
        again = Engine.load(state_dir=state)
        self.assertTrue(again.rows_are_local,
                        "the stamped on-demand row was not read back as local")

    def test_no_writer_constructs_a_publishable_row_without_the_stamp(self):
        # The behavioural tests above cover the writers that exist; this
        # covers the next one. A construction that can publish (any status
        # but the excluded and no-encoder rows, which publish nothing and
        # are the unstamped rows the header fallback already carries) must
        # pass measured_on explicitly, in the measuring writer and in both
        # merges alike.
        checked = 0
        for name in ("audit.py", "report.py"):
            path = os.path.join(PACKAGE_DIR, name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if not (isinstance(node.func, ast.Name)
                        and node.func.id == "AuditResult"):
                    continue
                keywords = {keyword.arg for keyword in node.keywords}
                status = next((keyword.value for keyword in node.keywords
                               if keyword.arg == "status"), None)
                if status is None and len(node.args) > 2:
                    status = node.args[2]
                if isinstance(status, ast.Name) and status.id in (
                        "EXCLUDED", "FAILED"):
                    continue
                checked += 1
                self.assertIn(
                    "measured_on", keywords,
                    f"{name}:{node.lineno} constructs an AuditResult with "
                    "no measured_on; a publishable row without the stamp is "
                    "attributed to the table header's build")
        self.assertGreaterEqual(checked, 3,
                                "the scan found no writer constructions to "
                                "check, so it proves nothing")


if __name__ == "__main__":
    unittest.main(verbosity=2)
