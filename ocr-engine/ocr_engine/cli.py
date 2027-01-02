"""Command line: image / batch / pdf / video / langs / doctor.

Two device-trial defects shaped this module (2027-01-01):

1. Common options written before the subcommand were swallowed, because the
   subcommand parser carried the same defaults as the parent and its defaults
   overwrote them -- an unoffered ``--lang`` before ``image`` read text
   instead of refusing. Defaults now live on the parent only; the subcommand
   copies use SUPPRESS, so a value before the command word is kept and a
   value after it overwrites it.
2. A missing numpy/Pillow/ffmpeg, and named engine failures generally, left
   as tracebacks. The heavy modules (imageops/pipeline, which import numpy
   and Pillow) are imported lazily behind a guard that names the missing
   package and how to install it (``dependency_missing``, exit 2), and every
   named engine error is printed ``code: detail`` with exit 2.

— سراج
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .const import LANGUAGES
from .errors import OcrEngineError

# import name -> the package a user installs to get it
_PACKAGES = {"numpy": "numpy", "PIL": "Pillow"}


def _band(value: str | None) -> tuple[str, float] | None:
    if not value:
        return None
    position, _, fraction = value.partition(":")
    if not fraction:
        raise argparse.ArgumentTypeError("band must look like bottom:0.25")
    if position not in ("bottom", "top", "middle"):
        raise argparse.ArgumentTypeError(
            f"band position must be bottom, top or middle, not {position!r}")
    try:
        share = float(fraction)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"band fraction must be a number, not {fraction!r}") from None
    if not 0 < share <= 1:
        raise argparse.ArgumentTypeError(
            f"band fraction must be in (0, 1], not {share}")
    return position, share


def _region(value: str | None):
    if not value:
        return None
    try:
        parts = [float(p) for p in value.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(
            "region must be left,top,right,bottom in 0..1") from None
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("region must be left,top,right,bottom in 0..1")
    left, top, right, bottom = parts
    if right <= left or bottom <= top:
        raise argparse.ArgumentTypeError(
            f"empty region {value!r}: right must exceed left and bottom "
            "must exceed top")
    return tuple(parts)


def _fps(value: str) -> float:
    try:
        rate = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"fps must be a number, not {value!r}") from None
    if rate <= 0:
        raise argparse.ArgumentTypeError(
            f"fps must be greater than zero, not {rate}")
    return rate


def _common(with_defaults: bool) -> argparse.ArgumentParser:
    """The options that apply to every subcommand, in either position.

    Only the parent copy carries defaults. The subcommand copy suppresses
    them, so argparse leaves a value written before the command word in
    place and lets a value written after it overwrite that value."""
    def default(value):
        return value if with_defaults else argparse.SUPPRESS

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", default=default("auto"), help="'auto' or a tesseract set like ara+eng (default auto)")
    common.add_argument("--psm", type=int, default=default(0), help="tesseract page segmentation mode; 0 = automatic (default)")
    common.add_argument("--min-conf", type=float, default=default(40.0), help="drop lines below this confidence (default 40)")
    common.add_argument("--band", type=_band, default=default(None), help="keep a band, e.g. bottom:0.25")
    common.add_argument("--region", type=_region, default=default(None), help="keep a region: left,top,right,bottom in 0..1")
    common.add_argument("--no-deskew", action="store_true", default=default(False))
    common.add_argument("--no-upscale", action="store_true", default=default(False))
    common.add_argument("--fast", action="store_true", default=default(False), help="single polarity pass, no retry")
    common.add_argument("--tessdata", default=default(None))
    common.add_argument("--tesseract", default=default(None))
    common.add_argument("--format", choices=["txt", "json", "tsv", "srt", "vtt"], default=default(None))
    common.add_argument("-o", "--out", default=default(None), help="write to this file instead of stdout")
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common(with_defaults=False)
    parser = argparse.ArgumentParser(prog="ocr_engine", parents=[_common(with_defaults=True)],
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
    p.add_argument("--fps", type=_fps, default=2.0)
    p.add_argument("--start", type=float, default=None)
    p.add_argument("--duration", type=float, default=None)
    p.add_argument("--video-psm", type=int, default=0)
    p.add_argument("--min-cue-conf", type=float, default=45.0)

    sub.add_parser("langs", help="list installed languages", parents=[common])
    sub.add_parser("doctor", help="check the environment", parents=[common])
    return parser


class _DependencyMissing(Exception):
    """A Python package the engine needs is not installed on this machine."""

    def __init__(self, module: str):
        self.module = module
        self.package = _PACKAGES.get(module, module)
        super().__init__(module)


def _load_engine():
    """Import the numpy/Pillow modules, naming what is missing if they are.

    imageops and pipeline import numpy and Pillow at module load; importing
    them at CLI load turned a missing package into a traceback before any
    command ran. The guard converts that into the declared
    dependency_missing answer."""
    try:
        from .imageops import SUPPORTED_SUFFIXES
        from .pipeline import OcrConfig, Reader, to_srt, to_tsv, to_vtt
    except ImportError as exc:
        module = (exc.name or "").split(".")[0]
        if not module:
            raise
        raise _DependencyMissing(module) from None
    return OcrConfig, Reader, to_srt, to_tsv, to_vtt, SUPPORTED_SUFFIXES


def _config(args, OcrConfig):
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


def _tesseract_code(exc: Exception) -> str:
    """The code for a TesseractError, mirroring engine.tesseract_error_code:
    the raise site's carried code first, the same text mapping after it, so
    one condition keeps one code on the CLI door and the contract door."""
    carried = getattr(exc, "code", None)
    if carried:
        return carried
    lowered = str(exc).lower()
    if "outside the supported range" in lowered:
        return "tesseract_version_unsupported"
    if "could not be read" in lowered:
        return "model_missing"
    if "configs" in lowered:
        return "model_missing"
    if "did not load" in lowered:
        return "language_not_loaded"
    if "format" in lowered:
        return "model_version_mismatch"
    return "tesseract_missing"


def _named(code: str, detail: object) -> int:
    print(f"{code}: {detail}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        OcrConfig, OcrEngine, to_srt, to_tsv, to_vtt, SUPPORTED_SUFFIXES = \
            _load_engine()
    except _DependencyMissing as exc:
        return _named(
            "dependency_missing",
            f"the {exc.package} package is not installed, and this engine "
            f"cannot read without it: install it with "
            f"'pip install {exc.package}' and run again")

    # These modules import Pillow, so they are imported only after the guard
    # above has passed; their error classes are the named failures the CLI
    # must print instead of raising.
    from .pdf import PdfError, PdfiumMissing
    from .tesseract import TesseractError
    from .video import VideoError

    try:
        if args.command == "langs":
            # Offered and installed, not merely installed: a declared-but-unoffered
            # model sitting in tessdata (urd, hin, ind, msa) is not a language
            # this engine will read, and listing it here offered it by the back door.
            engine = OcrEngine(OcrConfig(tessdata=args.tessdata, binary=args.tesseract))
            installed = engine.tesseract.available_langs()
            print("\n".join(sorted(installed & _offered_models())))
            return 0

        if args.command == "doctor":
            engine = OcrEngine(_config(args, OcrConfig))
            text = json.dumps(engine.describe(), indent=2, ensure_ascii=False) + "\n"
            buffer = getattr(sys.stdout, "buffer", None)
            if buffer is not None:
                buffer.write(text.encode("utf-8"))
                buffer.flush()
            else:
                sys.stdout.write(text)
            return 0

        engine = OcrEngine(_config(args, OcrConfig))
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
    except OcrEngineError as exc:
        return _named(exc.code, exc.detail)
    except PdfiumMissing as exc:
        return _named("pdf_renderer_missing", exc)
    except PdfError as exc:
        return _named("pdf_unreadable", exc)
    except VideoError as exc:
        return _named(getattr(exc, "code", None) or "video_undecodable", exc)
    except TesseractError as exc:
        return _named(_tesseract_code(exc), exc)
    except OSError as exc:
        # A path the process cannot read (missing, locked, no permission):
        # imageops re-raises those untouched precisely so they land here as
        # input_unreadable, a fact about the machine, not the file's format.
        return _named("input_unreadable", exc)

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
        try:
            Path(args.out).write_text(payload, encoding="utf-8")
        except OSError as exc:
            return _named("output_write_failed", exc)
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
