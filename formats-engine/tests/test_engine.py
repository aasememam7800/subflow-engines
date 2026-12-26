"""Tests for the formats engine.

The parsing tests use real captured FFmpeg listings, so a change that breaks
the fixed-width parsing fails here instead of silently producing an empty
capability table. The behavioural tests generate real media with the local
FFmpeg and check the engine's answers against what the tool actually does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from formats_engine.audit import (  # noqa: E402
    FAILED, VERIFIED, WRITTEN_UNREADABLE, AuditResult, _decodes, _verify,
    run_audit, summarise,
)
from formats_engine.catalog import Catalog, build_catalog, catalog_from_dict  # noqa: E402
from formats_engine.ffmpeg import Binaries, locate  # noqa: E402
from formats_engine.inventory import (  # noqa: E402
    CodecEntry, FormatEntry, Inventory, parse_codecs, parse_format_help, parse_formats,
)
from formats_engine.plan import audit_index, plan_transcode  # noqa: E402
from formats_engine.probe import probe_file  # noqa: E402
from formats_engine.report import build_report  # noqa: E402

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

    def test_saved_catalog_round_trip(self):
        catalog = build_catalog(locate())
        payload = json.loads(json.dumps(catalog.to_dict()))
        restored = catalog_from_dict(payload, locate())
        self.assertEqual(restored.counts(), catalog.counts())
        self.assertEqual(restored.muxers_for("mkv"), catalog.muxers_for("mkv"))
        self.assertEqual(restored.demuxers_for("mp4"), catalog.demuxers_for("mp4"))


class PlanTests(unittest.TestCase):
    def test_plan_for_known_target(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", intent="audio")
        self.assertTrue(plan.ok)
        self.assertEqual(plan.muxer, "flac")
        self.assertIn("0:a:0", plan.argv)
        self.assertEqual(plan.argv[-1], "out.flac")

    def test_unknown_target_is_refused(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.xyz")
        self.assertFalse(plan.ok)
        self.assertEqual(plan.refusal, "unknown_target")

    def test_target_without_extension_is_refused(self):
        plan = plan_transcode(fake_catalog(), "in.mp3", "out")
        self.assertEqual(plan.refusal, "target_without_extension")

    def test_same_path_is_refused(self):
        plan = plan_transcode(fake_catalog(), "a.wav", "a.wav")
        self.assertEqual(plan.refusal, "same_path")

    def test_missing_encoder_is_refused(self):
        catalog = fake_catalog_with(muxer_info={"wav": {"extensions": "wav"}},
                                    encoders=())
        plan = plan_transcode(catalog, "in.mp3", "out.wav")
        self.assertEqual(plan.refusal, "no_encoder")

    def test_audit_rows_are_judged_by_status_not_by_a_missing_key(self):
        audit = audit_index([
            {"muxer": "flac", "intent": "audio", "status": VERIFIED},
            {"muxer": "wav", "intent": "audio", "status": WRITTEN_UNREADABLE},
        ])
        self.assertTrue(audit[("flac", "audio")]["ok"])
        self.assertFalse(audit[("wav", "audio")]["ok"])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit)
        self.assertTrue(plan.ok, plan.detail)

    def test_measured_failure_blocks_the_plan(self):
        audit = audit_index([
            {"muxer": "flac", "intent": "audio", "status": FAILED, "ok": False,
             "detail": "muxer refused"},
        ])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit)
        self.assertEqual(plan.refusal, "audit_failed")

    def test_measured_success_allows_the_plan(self):
        audit = audit_index([
            {"muxer": "flac", "intent": "audio", "status": VERIFIED, "ok": True},
        ])
        plan = plan_transcode(fake_catalog(), "in.mp3", "out.flac", audit=audit)
        self.assertTrue(plan.ok)

    def test_video_plan_uses_two_streams(self):
        catalog = fake_catalog_with(
            formats=(FormatEntry(("mp4",), demux=True, mux=True),),
            muxer_info={"mp4": {"extensions": "mp4", "video": "libx264",
                                "audio": "aac"}},
            encoders=(CodecEntry("libx264", "video", False, ""),
                      CodecEntry("aac", "audio", False, "")),
        )
        plan = plan_transcode(catalog, "in.mkv", "out.mp4", intent="video")
        self.assertTrue(plan.ok, plan.detail)
        self.assertEqual(plan.video_codec, "libx264")
        self.assertEqual(plan.audio_codec, "aac")
        self.assertIn("0:v:0", plan.argv)
        self.assertIn("0:a:0?", plan.argv)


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

    def test_missing_file_is_reported(self):
        info = probe_file(os.path.join(self.tmp, "nope.wav"), self.binaries)
        self.assertEqual(info.reason, "file_not_found")

    def test_plan_matches_a_real_conversion(self):
        source = self._make("tone2.wav", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=0.2")
        info = probe_file(source, self.binaries, self.catalog)
        plan = plan_transcode(self.catalog, source, os.path.join(self.tmp, "o.flac"),
                              info=info)
        self.assertTrue(plan.ok)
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
        self.assertEqual(summary["attempts"], 4)
        self.assertEqual(summary["by_status"][VERIFIED], 1)
        self.assertEqual(summary["muxers_verified"], 1)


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
        ok, _, detail = _verify(self.binaries, path, "mp4", "audio", 20)
        self.assertFalse(ok)
        self.assertIn("streams", detail)

    def test_a_truncated_file_fails_the_read_back(self):
        path = os.path.join(self.tmp, "truncated.wav")
        with open(path, "wb") as handle:
            handle.write(b"RIFF0000WAVE")
        ok, _, detail = _verify(self.binaries, path, "wav", "audio", 20)
        self.assertFalse(ok)
        self.assertTrue(detail)

    def test_a_real_audio_file_passes(self):
        path = os.path.join(self.tmp, "good.wav")
        subprocess.run(
            [self.binaries.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", path],
            check=True,
        )
        ok, readback, detail = _verify(self.binaries, path, "wav", "audio", 20)
        self.assertTrue(ok, detail)
        self.assertIn("decoded", readback)

    def test_decodes_rejects_a_broken_file(self):
        path = os.path.join(self.tmp, "broken.wav")
        with open(path, "wb") as handle:
            handle.write(b"not audio at all")
        self.assertFalse(_decodes(self.binaries, path, "wav", 20))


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
            "summary": {"attempts": 2, "muxers_attempted": 2, "muxers_verified": 1,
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
