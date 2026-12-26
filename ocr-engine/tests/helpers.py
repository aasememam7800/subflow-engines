"""Small helpers the tests share. Kept out of conftest so a test can import them."""
from __future__ import annotations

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


def font(script: str = "latin") -> str:
    """A font file for this script, or a named skip.

    The fixtures need a real font to draw text into an image. A fixed path is a
    statement about one machine, so this asks the corpus builder's resolver and
    skips with the list of places tried rather than failing with "cannot open
    resource" on a platform that keeps its fonts somewhere else."""
    from tools.make_corpus import font_path

    try:
        return font_path(script)
    except FileNotFoundError as exc:
        pytest.skip(str(exc))
