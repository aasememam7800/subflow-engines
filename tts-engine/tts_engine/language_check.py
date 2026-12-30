"""Proving one voice per language, with measurements instead of assertions.

Each language gets a short two-line subtitle file written in that language, is
dubbed through the provider, and is verified. The matrix records the voice, the
language tag, how many voices the provider offers for it, and the measured
placement error.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass
from typing import List, Optional

from .dub import DubOptions, dub_file
from .providers import get_provider
from .targets import Target, covers, resolve_target, script_of_language
from .verify import readback, verify_dir

TOTAL_MS = 8000


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    name: str
    first: str
    second: str
    preferred_voice: str


LANGUAGES: List[LanguageSpec] = [
    LanguageSpec("ar", "Arabic", "أهلاً بيكم في اختبار الأصوات.", "كل سطر بيتظبط على وقته.", "ar-EG-SalmaNeural"),
    LanguageSpec("en", "English", "Welcome to the voice test.", "Every line lands on its time.", "en-US-AriaNeural"),
    LanguageSpec("fr", "French", "Bienvenue dans le test des voix.", "Chaque ligne tombe à son heure.", "fr-FR-YvetteNeural"),
    LanguageSpec("de", "German", "Willkommen beim Stimmentest.", "Jede Zeile sitzt an ihrer Zeit.", "de-DE-TanjaNeural"),
    LanguageSpec("tr", "Turkish", "Ses testine hoş geldiniz.", "Her satır kendi zamanında.", "tr-TR-EmelNeural"),
    LanguageSpec("ko", "Korean", "음성 테스트에 오신 것을 환영합니다.", "모든 문장이 제 시간에 맞춰집니다.", "ko-KR-SunHiNeural"),
    LanguageSpec("ja", "Japanese", "音声テストへようこそ。", "すべての行が正しい時間に収まります。", "ja-JP-NanamiNeural"),
    LanguageSpec("es", "Spanish", "Bienvenido a la prueba de voces.", "Cada línea cae en su tiempo.", "es-ES-ElviraNeural"),
    LanguageSpec("zh-Hans", "Chinese (Simplified)", "欢迎来到语音测试。", "每一行都落在它该在的时间。", "zh-CN-XiaoxiaoNeural"),
]


def srt_for(spec: LanguageSpec) -> str:
    return (f"1\n00:00:00,400 --> 00:00:03,200\n{spec.first}\n\n"
            f"2\n00:00:03,600 --> 00:00:07,000\n{spec.second}\n")


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


async def check_language(provider, spec: LanguageSpec, out_dir: str) -> dict:
    voices = await provider.list_voices()
    offered = [v for v in voices if covers(v.locale, spec.code)]
    preferred = next((v for v in offered if v.short_name == spec.preferred_voice), None)
    resolved = resolve_target(voices, spec.code, preferred.short_name if preferred else "")
    chosen = next(v for v in voices if v.short_name == resolved.voice)

    lang_dir = os.path.join(out_dir, resolved.label())
    src = os.path.join(out_dir, "src", f"{resolved.label()}.srt")
    _write(src, srt_for(spec))
    opts = DubOptions(voice=resolved.voice, out_dir=lang_dir, provider=provider.name,
                      fmt="mp3", total_ms=TOTAL_MS, language=resolved.language)
    report = await dub_file(src, opts, provider)
    result = verify_dir(lang_dir)

    # a written file counts only after it has been read back and parsed
    files = {k: os.path.join(lang_dir, v) for k, v in report["files"].items()}
    kinds = {"mp3": "audio", "wav": "audio", "srt": "subtitles",
             "words_vtt": "subtitles", "report_json": "report", "report_md": "report"}
    expected = {"sample_rate": report.get("sample_rate", 48000),
                "total_ms": report["totals"]["total_ms"],
                "cues": report["totals"].get("srt_expected_cues")}
    readbacks = {}
    for key, path in files.items():
        back = readback(path, kinds.get(key, "other"), expected)
        readbacks[key] = {"path": path, "ok": back["ok"], "detail": back["detail"]}
    file_reasons = [f"{k}: {v['detail']}" for k, v in readbacks.items() if not v["ok"]]
    verified = bool(result["ok"] and not file_reasons)

    genders = {}
    for voice in offered:
        genders[voice.gender or "unknown"] = genders.get(voice.gender or "unknown", 0) + 1
    return {
        "language": spec.code,
        "name": spec.name,
        "tag_used": resolved.language,
        "script": script_of_language(chosen.locale),
        "voice": chosen.short_name,
        "voice_locale": chosen.locale,
        "voice_gender": chosen.gender,
        "voices_offered": len(offered),
        "voices_by_gender": genders,
        "more_than_one_voice": len(offered) > 1,
        "preferred_voice_found": preferred is not None,
        "cues": report["totals"]["cues"],
        "spoken": report["totals"]["spoken"],
        "failed": report["totals"]["failed"],
        "track_ms": report["totals"]["total_ms"],
        "placement_mean_ms": result["onset_offset_ms"]["mean_abs"],
        "placement_max_ms": result["onset_offset_ms"]["max_abs"],
        "verify_ok": result["ok"],
        "verified": verified,
        "reasons": result["reasons"] + file_reasons,
        "warnings": report["warnings"],
        "files": files,
        "files_verified": readbacks,
    }


async def check_all(provider_name: str, out_dir: str,
                    languages: Optional[List[str]] = None,
                    online_consent: bool = False, state_path: str = "") -> dict:
    provider = get_provider(provider_name)
    # Same gate as every other entry point, before the catalogue fetch:
    # an online provider sends each sample line to the service.
    from .privacy import require_consent
    require_consent(provider, state_path=state_path,
                    affirmed_this_run=online_consent)
    specs = LANGUAGES
    if languages:
        wanted = {l.strip().lower() for l in languages}
        specs = [s for s in LANGUAGES if s.code.lower() in wanted or s.name.lower() in wanted]
    rows = []
    for spec in specs:
        rows.append(await check_language(provider, spec, out_dir))
    matrix = {
        "provider": provider_name,
        "total_ms_per_language": TOTAL_MS,
        "languages": rows,
        "ok": all(r["verified"] and r["failed"] == 0 for r in rows),
        "verified_means": "every written file was read back and parsed, and verify_dir passed",
    }
    _write(os.path.join(out_dir, "matrix.json"), json.dumps(matrix, ensure_ascii=False, indent=2))
    _write(os.path.join(out_dir, "matrix.md"), matrix_markdown(matrix))
    return matrix


def matrix_markdown(matrix: dict) -> str:
    lines = [
        "# Voices per language",
        "",
        f"Provider: `{matrix['provider']}`. Two cues per language, "
        f"{matrix['total_ms_per_language'] / 1000:.0f} s track.",
        "",
        "| language | tag | script | voice | gender | voices offered | male / female | placement mean / max | verify |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in matrix["languages"]:
        offered = (f"{row['voices_offered']} "
                   f"({'more than one' if row['more_than_one_voice'] else 'one only'})")
        verdict = "ok" if row["verified"] else "FAILED: " + "; ".join(row["reasons"])
        by_gender = row["voices_by_gender"]
        split = f"{by_gender.get('Male', 0)} / {by_gender.get('Female', 0)}"
        lines.append(
            f"| {row['name']} | `{row['tag_used']}` | {row['script']} | `{row['voice']}` | "
            f"{row['voice_gender']} | {offered} | {split} | "
            f"{row['placement_mean_ms']} / {row['placement_max_ms']} ms | {verdict} |")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tts_engine.language_check")
    parser.add_argument("--out", default="out/languages")
    parser.add_argument("--provider", required=True,
                        help="voice provider, chosen explicitly (edge = online Edge service)")
    parser.add_argument("--online-consent", action="store_true",
                        help="affirm the privacy notice for an online provider: "
                             "each sample line is sent to the service over the internet")
    parser.add_argument("--state-dir", default=None,
                        help="directory holding engine-state.json, where a consent "
                             "record persists")
    parser.add_argument("--languages", default=None, help="comma separated subset")
    args = parser.parse_args(argv)
    langs = args.languages.split(",") if args.languages else None
    state_path = (os.path.join(args.state_dir, "engine-state.json")
                  if args.state_dir else "")
    matrix = asyncio.run(check_all(args.provider, args.out, langs,
                                   online_consent=args.online_consent,
                                   state_path=state_path))
    print(matrix_markdown(matrix))
    return 0 if matrix["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
