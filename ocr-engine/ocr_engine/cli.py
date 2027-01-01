"""Command line: image / batch / pdf / video / langs / doctor."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .const import LANGUAGES
from .errors import UnsupportedLanguageError
from .imageops import SUPPORTED_SUFFIXES
from .pipeline import OcrConfig, Reader as OcrEngine, to_srt, to_tsv, to_vtt


def _band(value: str | None) -> tuple[str, float] | None:
    if not value:
        return None
    position, _, fraction = value.partition(":")
    if not fraction:
        raise argparse.ArgumentTypeError("band must look like bottom:0.25")
    return position, float(fraction)


def _region(value: str | None):
    if not value:
        return None
    parts = [float(p) for p in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("region must be left,top,right,bottom in 0..1")
    return tuple(parts)


def _common() -> argparse.ArgumentParser:
    """The options that apply to every subcommand, in either position."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", default="auto", help="'auto' or a tesseract set like ara+eng (default auto)")
    common.add_argument("--psm", type=int, default=0, help="tesseract page segmentation mode; 0 = automatic (default)")
    common.add_argument("--min-conf", type=float, default=40.0, help="drop lines below this confidence (default 40)")
    common.add_argument("--band", type=_band, default=None, help="keep a band, e.g. bottom:0.25")
    common.add_argument("--region", type=_region, default=None, help="keep a region: left,top,right,bottom in 0..1")
    common.add_argument("--no-deskew", action="store_true")
    common.add_argument("--no-upscale", action="store_true")
    common.add_argument("--fast", action="store_true", help="single polarity pass, no retry")
    common.add_argument("--tessdata", default=None)
    common.add_argument("--tesseract", default=None)
    common.add_argument("--format", choices=["txt", "json", "tsv", "srt", "vtt"], default=None)
    common.add_argument("-o", "--out", default=None, help="write to this file instead of stdout")
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common()
    parser = argparse.ArgumentParser(prog="ocr_engine", parents=[common],
                                     description="Read text from images, PDFs and video frames.")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (("image", "one image"), ("batch", "every image in a folder")):
        p = sub.add_parser(name, help=help_text, parents=[common])
        p.add_argument("path")

    p = sub.add_parser("pdf", help="PDF pages", parents=[common])
    p.add_argument("path")
    p.add_argument("--dpi", type=int, default=200)
    p.add_argument("--first", type=int, default=None)
    p.add_argument("--last", type=int, default=None)

    p = sub.add_parser("video", help="timed text from video frames", parents=[common])
    p.add_argument("path")
    p.add_argument("--fps", type=float, default=2.0)
    p.add_argument("--start", type=float, default=None)
    p.add_argument("--duration", type=float, default=None)
    p.add_argument("--video-psm", type=int, default=0)
    p.add_argument("--min-cue-conf", type=float, default=45.0)

    sub.add_parser("langs", help="list installed languages", parents=[common])
    sub.add_parser("doctor", help="check the environment", parents=[common])
    return parser


def _config(args) -> OcrConfig:
    return OcrConfig(
        lang=args.lang,
        psm=args.psm,
        min_conf=args.min_conf,
        strategy="fast" if args.fast else "auto",
        deskew=not args.no_deskew,
        upscale=not args.no_upscale,
        band=args.band,
        region=args.region,
        tessdata=args.tessdata,
        binary=args.tesseract,
        video_psm=getattr(args, "video_psm", 0),
        min_cue_conf=getattr(args, "min_cue_conf", 45.0),
    )


def _offered_models() -> set[str]:
    """Model names this engine offers, from the declaration itself."""
    models = set()
    for row in LANGUAGES:
        if row.get("offered_for"):
            models.update(row["model"].split("+"))
    return models


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "langs":
        # Offered and installed, not merely installed: a declared-but-unoffered
        # model sitting in tessdata (urd, hin, ind, msa) is not a language
        # this engine will read, and listing it here offered it by the back door.
        engine = OcrEngine(OcrConfig(tessdata=args.tessdata, binary=args.tesseract))
        installed = engine.tesseract.available_langs()
        print("\n".join(sorted(installed & _offered_models())))
        return 0

    if args.command == "doctor":
        engine = OcrEngine(_config(args))
        text = json.dumps(engine.describe(), indent=2, ensure_ascii=False) + "\n"
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:
            buffer.write(text.encode("utf-8"))
            buffer.flush()
        else:
            sys.stdout.write(text)
        return 0

    engine = OcrEngine(_config(args))
    try:
        if args.command == "image":
            result = engine.image(args.path)
            default_format = "txt"
        elif args.command == "batch":
            folder = Path(args.path)
            if not folder.is_dir():
                print(f"not a directory: {folder}", file=sys.stderr)
                return 2
            files = sorted(p for p in folder.iterdir() if p.suffix.lower() in SUPPORTED_SUFFIXES)
            if not files:
                print(f"no images in {folder}", file=sys.stderr)
                return 2
            result = engine.images(files)
            default_format = "txt"
        elif args.command == "pdf":
            result = engine.pdf(args.path, dpi=args.dpi, first=args.first, last=args.last)
            default_format = "txt"
        elif args.command == "video":
            result = engine.video(args.path, fps=args.fps, start=args.start, duration=args.duration)
            default_format = "srt"
        else:  # pragma: no cover
            raise SystemExit(f"unknown command {args.command}")
    except UnsupportedLanguageError as exc:
        print(f"{exc.code}: {exc.detail}", file=sys.stderr)
        return 2

    fmt = args.format or default_format
    if fmt == "json":
        payload = json.dumps(result.to_dict(), indent=2, ensure_ascii=False)
    elif fmt == "tsv":
        payload = to_tsv(result)
    elif fmt == "srt":
        payload = to_srt(result)
    elif fmt == "vtt":
        payload = to_vtt(result)
    else:
        payload = result.text + ("\n" if result.text and not result.text.endswith("\n") else "")

    if args.out:
        Path(args.out).write_text(payload, encoding="utf-8")
        print(f"wrote {args.out} ({len(payload)} bytes)", file=sys.stderr)
    else:
        # bytes, not text: a Windows console is UTF-8 through WriteConsoleW, but a
        # redirected or piped stdout uses the ANSI code page, and a payload carrying
        # Arabic died with UnicodeEncodeError and wrote zero bytes where a POSIX pipe
        # was fine. The product's output path cannot depend on the code page.
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:
            buffer.write(payload.encode("utf-8"))
            buffer.flush()
        else:
            sys.stdout.write(payload)
    return 0
