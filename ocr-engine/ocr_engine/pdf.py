"""PDF pages, rendered to images with pdfium.

pdfium is the bundled renderer (BSD-3-Clause, pinned at build time). Poppler is
never in the installer, so nothing here shells out to it: a machine without
pdfium gets a named error, not a different pipeline.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image


class PdfError(RuntimeError):
    pass


class PdfiumMissing(PdfError):
    """The bundled renderer is not in this build."""


def _pdfium():
    try:
        import pypdfium2
    except ImportError as exc:  # the bundled renderer is missing from the build
        raise PdfiumMissing(
            "pdfium is not available in this build, so no PDF page can be "
            "rendered") from exc
    return pypdfium2


def _open(path: str | Path):
    pdfium = _pdfium()
    try:
        return pdfium.PdfDocument(str(path))
    except Exception as exc:  # pdfium's own error type varies by version
        raise PdfError(f"{str(path)!r} did not open as a PDF: {exc}") from exc


def page_count(path: str | Path) -> int:
    document = _open(path)
    try:
        return len(document)
    finally:
        document.close()


def render_pages(path: str | Path, *, dpi: int = 200, first: int | None = None,
                 last: int | None = None):
    """Yield (index, image) for each requested page, zero-based."""
    document = _open(path)
    # a filled form's values live in the widget annotations; without this they were
    # silently missing from the reading
    try:
        document.init_forms()
    except Exception:  # a document with no form is not a failure
        pass
    scale = dpi / 72.0
    total = len(document)
    start = 0 if first is None else max(0, int(first))
    stop = total if last is None else min(total, int(last))
    try:
        for index in range(start, stop):
            page = document[index]
            try:
                # a 14400 pt page at 200 dpi is 1600 megapixels, about 4.8 GB: the
                # same cap the image path enforces applies to a rendered page
                from .const import MAX_IMAGE_PIXELS
                width, height = page.get_size()
                page_scale = scale
                if width * height * scale * scale > MAX_IMAGE_PIXELS:
                    page_scale = (MAX_IMAGE_PIXELS / (width * height)) ** 0.5
                image = page.render(scale=page_scale).to_pil()
            except Exception as exc:
                # a page that will not render is reported by number and the read
                # carries on, instead of losing every page already read
                yield index, exc
                continue
            finally:
                page.close()
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            yield index, image
    finally:
        document.close()


def render_page(path: str | Path, index: int, *, dpi: int = 200) -> Image.Image:
    for _index, image in render_pages(path, dpi=dpi, first=index, last=index + 1):
        return image
    raise PdfError(f"{str(path)!r} has no page {index + 1}")
