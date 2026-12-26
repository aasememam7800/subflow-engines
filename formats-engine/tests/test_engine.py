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
import shutil
import subprocess
import sys
import tempfile
import threading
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
    codes = set()
    for line in text.splitlines():
        if line.startswith("## Run error codes"):
            break
        if line.startswith("| `") and line.count("|") >= 3:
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
                    ):
                        codes.add(keyword.value.value)
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if (
                        isinstance(key, ast.Constant)
                        and key.value in ("reason", "refusal")
                        and isinstance(value, ast.Constant)
                        and isinstance(value.value, str)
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
        catalog = build_catalog(locate())
        self.assertTrue(catalog.demuxers_for("wav"))
        self.assertTrue(catalog.demuxers_for("ts"))
        self.assertIn("wav", catalog.demuxers_for("wav"))

    def test_saved_catalog_round_trip(self):
        catalog = build_catalog(locate())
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
        catalog = build_catalog(locate())
        restored = catalog_from_dict(json.loads(json.dumps(catalog.to_dict())), locate())
        for kind, codec in (("video", "h264"), ("video", "webp"), ("video", "vp8"),
                            ("video", "flv1"), ("audio", "mp3"), ("audio", "dts")):
            self.assertEqual(
                restored.resolve_encoder_name(kind, codec),
                catalog.resolve_encoder_name(kind, codec),
                f"{kind}/{codec}",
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
        cls.catalog = build_catalog(cls.binaries)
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
        cls.catalog = build_catalog(cls.binaries)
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
                          "declared", "output_bytes", "extension", "readback"):
                self.assertEqual(back[field], written[field],
                                 f"{original.muxer}/{field} changed on the way through")
        plan = plan_transcode(
            self.catalog, "in.mp3", os.path.join(self.tmp, "x.flac"),
            audit=audit_index(merged["results"]),
        )
        self.assertTrue(plan.ok, plan.detail)
        self.assertEqual(plan.muxer, "flac")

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
        cls.catalog = build_catalog(cls.binaries)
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
        with mock.patch.object(probe_module, "_tail_check", side_effect=lambda result, _b: result):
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
        with mock.patch.object(probe_module, "_tail_check", side_effect=lambda info, _b: info):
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
        cls.catalog = build_catalog(cls.binaries)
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
        cls.catalog = build_catalog(cls.binaries)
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
        cls.engine = Engine.load(cls.capability, cls.audit)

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
        cls.catalog = build_catalog(cls.binaries)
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
        "no_streams", "no_audio_stream", "undecodable_audio_codec", "truncated",
        "decode_failed", "unknown_target", "no_measurement", "audit_failed",
        "no_encoder", "input_no_audio", "input_no_video", "input_no_subtitle",
        "container_needs_video", "same_path", "target_without_extension",
        "input_unreadable",
    }

    @classmethod
    def setUpClass(cls):
        cls.engine = Engine.load()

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
        catalog = build_catalog(binaries)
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


def walk(document, path=""):
    """Yield (path, value) for every leaf, treating an envelope as a leaf.

    A nested document that carries its own schema - the pinned version-1
    decision inside a run result - is validated against that schema, not this
    one, so it is left whole.
    """
    if isinstance(document, dict):
        if set(document) == set(contract.ENVELOPE_KEYS):
            yield path, document
            return
        if "schema" in document and document["schema"] != contract.CONTRACT_VERSION:
            return
        for key, value in document.items():
            child = f"{path}.{key}" if path else key
            yield from walk(value, child)
        return
    if isinstance(document, list):
        for index, item in enumerate(document):
            yield from walk(item, f"{path}[{index}]")
        return
    yield path, document


class SharedContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = Engine.load()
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
            for path, value in walk(document):
                if isinstance(value, bool) or value is None:
                    continue
                if isinstance(value, (int, float)):
                    self.fail(f"{name}:{path} is a bare number {value!r}")

    def test_every_envelope_says_what_it_is_and_when_it_expires(self):
        for name, document in self.documents():
            for path, envelope in walk(document):
                if not isinstance(envelope, dict):
                    continue
                self.assertEqual(tuple(envelope), contract.ENVELOPE_KEYS, path)
                self.assertIn(envelope["basis"], ("measured", "derived"), path)
                self.assertTrue(envelope["unit"], path)
                self.assertTrue(envelope["sample"], path)
                self.assertTrue(envelope["source"], path)
                if envelope["basis"] == "derived":
                    self.assertTrue(envelope["derived_from"], path)
                if envelope["value"] is not None:
                    self.assertTrue(envelope["measured_at"], path)
                    self.assertTrue(envelope["expires_at"], path)

    def test_every_null_field_is_listed_as_not_applicable(self):
        for name, document in self.documents():
            listed = {_plain(item["field"]) for item in document["not_applicable"]}
            for path, value in walk(document):
                if value is None:
                    plain = _plain(path)
                    explained = any(
                        plain == field or plain.startswith(field + ".")
                        for field in listed
                    )
                    self.assertTrue(explained,
                                    f"{name}:{path} is null but not explained")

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
        self.assertFalse(self.manifest["resources"]["gpu"])
        self.assertIn("languages",
                      {item["field"] for item in self.manifest["not_applicable"]})
        self.assertIn("languages",
                      {item["field"] for item in self.capabilities["not_applicable"]})

    def test_the_costs_are_measured_rows(self):
        rows = [item for item in self.capabilities["costs"]
                if item["operation"] == "convert"]
        self.assertGreater(len(rows), 100)
        for item in rows:
            self.assertEqual(tuple(item), contract.COST_ROW_KEYS)
            self.assertEqual(tuple(item["cost"]), contract.COST_KEYS)
            self.assertEqual(item["cost"]["wall_clock_seconds"]["basis"], "measured")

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
        self.assertGreater(output["bytes"]["value"], 0)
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
            on_progress=on_progress, cancel=stop,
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

    def test_a_job_with_no_target_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            self.engine.run({"operation": "convert",
                             "inputs": [{"kind": "media", "path": self.source}]})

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

    def test_a_state_dir_holds_this_engines_tables_under_its_id(self):
        paths = contract.state_paths("/store")
        self.assertEqual(paths["capability"], "/store/formats-engine/capability.json")
        self.assertEqual(paths["audit"], "/store/formats-engine/audit.json")
        state = self.capabilities["state"]
        self.assertEqual(state["key"], contract.ENGINE_ID)
        self.assertIn(contract.ENGINE_ID, state["files"]["capability"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
