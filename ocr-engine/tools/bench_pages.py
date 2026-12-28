"""A page corpus, and the matrix measured on it.

A line on a plain background is the easiest thing an OCR engine will ever see.
These are pages: several lines, a heading, digits and punctuation, and for Arabic
the forms the easy corpus never contains, ta-marbuta against ha, the hamza
carriers, and a vocalised word.

    python3 tools/bench_pages.py --langs ar
    python3 tools/bench_pages.py

Writes .cache/pages/<tag>_<page>_<condition>.png and reports/bench_pages_<tag>.json.
Each read is scored twice: raw character error and normalised, because the
normalised number folds away exactly the errors Arabic actually makes.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

CACHE = ROOT / ".cache" / "pages"
FONTS = {
    "ar": "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    "en": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "fr": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "de": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "tr": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "es": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "ko": str(ROOT / "fonts" / "NotoSansKR-Regular.ttf"),
    "ja": str(ROOT / "fonts" / "NotoSansJP-Regular.otf"),
    "zh-Hans": str(ROOT / "fonts" / "NotoSansSC-Regular.otf"),
}

# The Arabic page carries what the line corpus never did: ta-marbuta against ha,
# every hamza carrier, and a vocalised word, so the metric cannot quietly forgive
# them.
PAGES = {
    "ar": [
        ["تقرير الاجتماع الأسبوعي", "مدرسة اللغة العربية في القاهرة", "الأسئلة والأجوبة مكتوبة هنا",
         "هذه كلمة مشكَّلة: مُحَمَّد", "المبلغ ١٢٣٤ جنيهًا مصريًا"],
        ["قائمة المهام اليومية", "إصلاح المؤسسة قبل الظهر", "مسؤولية الفريق واضحة",
         "سؤال وجواب مع المدير", "التاريخ ٢٠٢٦/١٢/٢٦"],
    ],
    "en": [
        ["Weekly meeting report", "The quick brown fox jumps over 13 lazy dogs.",
         "Meeting moved to Thursday at 9:30 in room 214.", "Total: 1,234.56 EGP"],
        ["Daily task list", "Subtitle engine version 4 is ready for review.",
         "Owner: the platform team", "Date 2026/12/26"],
    ],
    "fr": [
        ["Rapport de réunion", "Le sous-titre français est prêt pour la révision.",
         "La réunion est déplacée à jeudi, neuf heures et demie.", "Total : 1 234,56"],
        ["Liste des tâches", "Le propriétaire est l'équipe plateforme.",
         "Date 26/12/2026", "Merci de confirmer"],
    ],
    "de": [
        ["Wochenbericht", "Der Untertitel ist fertig für die Prüfung.",
         "Die Besprechung ist am Donnerstag um halb zehn.", "Summe: 1.234,56"],
        ["Tagesliste", "Verantwortlich ist das Plattformteam.", "Datum 26.12.2026",
         "Bitte bestätigen"],
    ],
    "tr": [
        ["Haftalık toplantı raporu", "Altyazı inceleme için hazır durumda.",
         "Toplantı perşembe günü saat dokuz buçukta.", "Toplam: 1.234,56"],
        ["Günlük görev listesi", "Sorumlu ekip platform ekibi.", "Tarih 26.12.2026",
         "Lütfen onaylayın"],
    ],
    "es": [
        ["Informe de la reunión", "El subtítulo está listo para la revisión.",
         "La reunión es el jueves a las nueve y media.", "Total: 1.234,56"],
        ["Lista de tareas", "El responsable es el equipo de plataforma.",
         "Fecha 26/12/2026", "Confirma, por favor"],
    ],
    "ko": [
        ["주간 회의 보고서", "이것은 화면에 표시된 텍스트입니다",
         "회의는 목요일 오전 아홉 시 반입니다", "합계 1,234.56"],
        ["일일 작업 목록", "담당 팀은 플랫폼 팀입니다", "날짜 2026/12/26", "확인 바랍니다"],
    ],
    "ja": [
        ["週次会議の報告", "これは画面に表示されたテキストです",
         "会議は木曜日の午前九時半からです", "合計 1,234.56"],
        ["日次タスク一覧", "担当はプラットフォームチームです", "日付 2026/12/26",
         "確認してください"],
    ],
    "zh-Hans": [
        ["每周会议报告", "这是屏幕上的文字，用来测试识别。", "会议改到星期四上午九点半。",
         "合计 1,234.56"],
        ["每日任务清单", "负责团队是平台团队", "日期 2026/12/26", "请确认"],
    ],
}

# Which script each page set is written in. A tag is a language and a face draws a
# script; the two are not the same list, and the page guard asks the face a question
# about the script. Five Latin-script languages share one face, and one script each
# for the rest.
SCRIPT_OF = {
    "ar": "arabic",
    "en": "latin", "fr": "latin", "de": "latin", "tr": "latin", "es": "latin",
    "ko": "korean", "ja": "japanese", "zh-Hans": "chinese",
}

CONDITIONS = ("clean", "small", "dark", "outlined")


def _font(tag: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONTS[tag], size)


def render(tag: str, lines: list[str], condition: str) -> Image.Image:
    width, height = 1240, 900
    background = (18, 20, 26) if condition == "dark" else (252, 252, 250)
    ink = (240, 240, 240) if condition == "dark" else (18, 18, 18)
    img = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(img)
    size = 34 if condition == "small" else 46
    font = _font(tag, size)
    y = 70
    right_to_left = tag == "ar"
    for index, line in enumerate(lines):
        line_font = _font(tag, size + (8 if index == 0 else 0))
        stroke = 2 if condition == "outlined" else 0
        if right_to_left:
            draw.text((width - 70, y), line, font=line_font, fill=ink,
                      anchor="ra", direction="rtl", language="ar",
                      stroke_width=stroke, stroke_fill=(255, 255, 255)
                      if condition == "dark" else (0, 0, 0))
        else:
            draw.text((70, y), line, font=line_font, fill=ink, anchor="la",
                      stroke_width=stroke,
                      stroke_fill=(255, 255, 255) if condition == "dark" else (0, 0, 0))
        y += int(size * 2.1) + (10 if index == 0 else 0)
    return img


def build(languages) -> list[dict]:
    CACHE.mkdir(parents=True, exist_ok=True)
    manifest = []
    for tag in languages:
        for page_index, lines in enumerate(PAGES[tag]):
            for condition in CONDITIONS:
                path = CACHE / f"{tag}_{page_index}_{condition}.png"
                render(tag, lines, condition).save(path)
                manifest.append({"tag": tag, "page": page_index, "condition": condition,
                                 "file": str(path.relative_to(ROOT)),
                                 "text": "\n".join(lines)})
    (CACHE / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False,
                                                    indent=1) + "\n", encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--langs", default="")
    parser.add_argument("--reads", type=int, default=2)
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args(argv)

    from ocr_engine import create_engine
    from ocr_engine.text import cer, digit_equivalent_cer, normalized_cer

    tags = [tag for tag in (args.langs.split(",") if args.langs else PAGES)]
    manifest_path = CACHE / "manifest.json"
    if args.rebuild or not manifest_path.exists():
        manifest = build(list(PAGES))
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    import tempfile
    work = Path(tempfile.mkdtemp(prefix="bench-pages-"))
    engine = create_engine(state_path=str(work / "state" / "state.json"))
    summary = []
    for tag in tags:
        rows = []
        for item in [row for row in manifest if row["tag"] == tag]:
            for read in range(args.reads):
                started = time.monotonic()
                result = engine.run({"job_id": f"{tag}-{item['page']}-{item['condition']}-{read}",
                                     "operation": "read",
                                     "inputs": [{"kind": "image",
                                                 "path": str(ROOT / item["file"])}],
                                     "options": {"lang": tag},
                                     "outputs_dir": str(work / "out")},
                                    progress=lambda event: None,
                                    cancel=lambda: False)
                elapsed = round((time.monotonic() - started) * 1000, 1)
                document = json.loads((work / "out" / "out.json").read_text(encoding="utf-8")) \
                    if result["status"] == "ok" else {"text": ""}
                text = document.get("text", "")
                rows.append({"page": item["page"], "condition": item["condition"],
                             "read": read, "ms": elapsed, "status": result["status"],
                             "raw_cer": round(cer(item["text"], text), 4),
                             "cer": round(normalized_cer(item["text"], text), 4),
                             # numerals compared by value as well as by script: a
                             # repair of ١٥٠٠ to 1500 must move this number, and
                             # replacing digits with other digits must not
                             "cer_by_value": round(
                                 digit_equivalent_cer(item["text"], text), 4),
                             "hypothesis": text, "reference": item["text"]})
        by_condition = {}
        for condition in CONDITIONS:
            values = [row["cer"] for row in rows if row["condition"] == condition]
            raws = [row["raw_cer"] for row in rows if row["condition"] == condition]
            values_by_value = [row["cer_by_value"] for row in rows
                               if row["condition"] == condition]
            if values:
                by_condition[condition] = {
                    "cer": sorted(values)[len(values) // 2],
                    "cer_values": values,
                    "raw_cer": sorted(raws)[len(raws) // 2],
                    "raw_values": raws,
                    "cer_by_value": sorted(values_by_value)[len(values_by_value) // 2],
                    "cer_by_value_values": values_by_value}
        document = {"language": tag, "reads_per_condition": args.reads,
                    "conditions": by_condition, "rows": rows,
                    "cer_values": [row["cer"] for row in rows],
                    "raw_cer_values": [row["raw_cer"] for row in rows],
                    "ms_values": [row["ms"] for row in rows],
                    "n": len(rows)}
        (ROOT / "reports" / f"bench_pages_{tag}.json").write_text(
            json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        worst = max(document["cer_values"]) if document["cer_values"] else None
        worst_raw = max(document["raw_cer_values"]) if document["raw_cer_values"] else None
        summary.append({"language": tag, "n": len(rows), "worst_cer": worst,
                        "worst_raw_cer": worst_raw,
                        "by_condition": {k: v["cer"] for k, v in by_condition.items()}})
        print(f"{tag:8s} worst normalised {worst} raw {worst_raw} "
              f"{json.dumps({k: v['cer'] for k, v in by_condition.items()})}", flush=True)
    (ROOT / "reports" / "bench_pages.json").write_text(
        json.dumps({"reads_per_condition": args.reads, "rows": summary},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
