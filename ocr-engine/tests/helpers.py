"""Small helpers the tests share. Kept out of conftest so a test can import them."""
from __future__ import annotations

from pathlib import Path

import pytest


def require_model(name: str) -> None:
    """Skip a language test when its model is not in this archive, and say where to
    get it.

    The product ships ara and eng; the other seven are optional downloads. A bare
    skip would hide that, so the message names the file and its public source, and
    a reviewer who wants to exercise the path can drop it in tessdata and re-run."""
    from ocr_engine.tesseract import find_tessdata

    installed = {p.stem for p in find_tessdata().glob("*.traineddata")}
    if name not in installed:
        pytest.skip(f"needs {name}.traineddata, which this archive does not ship: it "
                    f"is an optional public download from "
                    f"https://github.com/tesseract-ocr/tessdata_fast (tessdata_best for "
                    f"accuracy). Put it in tessdata/ and re-run; the matrix with every "
                    f"model runs on a developer checkout")


def package_tessdata():
    """The package's own tessdata, or a named skip.

    The review bundle carries source, tests and the built corpus, not the 28 MB of
    models: a reviewer who wants the model-copying tests extracts the shipped
    archive's tessdata/ beside the bundle. Without one of those, those tests skip by
    name rather than erroring, because an error count reads as broken code."""
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parents[1]
    for candidate in (root / "tessdata", root.parent / "tessdata"):
        if (candidate / "eng.traineddata").exists():
            return candidate
    pytest.skip("needs tessdata/ beside the package (eng.traineddata at least): the "
                "review bundle does not carry the 28 MB of models, so extract the "
                "shipped archive's tessdata/ here to run this. The shipped archive and "
                "the dev archive both carry it")


def require_langs(*names: str) -> None:
    """Skip only when the language models the test needs are not installed anywhere.

    This is the narrow gate: a test that needs a working tesseract with eng and ara
    runs wherever those models are, whether they come from the package or from the
    system. Only a test that copies the package's own models needs package_tessdata,
    and gating the rest on it turned twenty passing tests into skips."""
    from ocr_engine.tesseract import Tesseract, find_tessdata

    installed = {p.stem for p in find_tessdata().glob("*.traineddata")}
    missing = [name for name in names if name not in installed]
    if missing:
        pytest.skip(f"needs the {', '.join(missing)} model(s), and no tessdata on this "
                    f"machine has them: extract the shipped archive's tessdata/ beside "
                    f"the bundle, or fetch the model from "
                    f"https://github.com/tesseract-ocr/tessdata_fast")


PACKAGE_FONTS = Path(__file__).resolve().parent / "assets" / "fonts"
PACKAGE_FONT_FILES = {"latin": "DejaVuSans.ttf", "french": "DejaVuSans.ttf",
                      "german": "DejaVuSans.ttf", "turkish": "DejaVuSans.ttf",
                      "spanish": "DejaVuSans.ttf", "english": "DejaVuSans.ttf",
                      "arabic": "NotoSansArabic-Regular.ttf"}


def font(script: str = "latin"):
    """A font path for a test that renders text, resolved from the package first.

    A font taken from the machine makes the suite a statement about the machine: the
    Windows runner failed fourteen drawing tests with PIL's "cannot open resource",
    because the resolver's candidates were Linux paths and one Windows path it could
    not open. The package carries a font for the Latin scripts, and the path is
    checked to exist before it is returned, so a missing font says so by name instead
    of failing inside a drawing call."""
    from tools.make_corpus import font_path

    candidates = []
    packaged = PACKAGE_FONT_FILES.get(script)
    if packaged:
        candidates.append(PACKAGE_FONTS / packaged)
    try:
        candidates.append(Path(font_path(script)))
    except FileNotFoundError as exc:
        if not candidates:
            pytest.skip(str(exc))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    pytest.skip(f"no font for {script} in the package or on this machine; tried: "
                + ", ".join(str(c) for c in candidates))
