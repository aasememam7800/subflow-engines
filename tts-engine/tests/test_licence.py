"""The licence is part of the deliverable: proprietary, and honest about its parts."""
import json
import os
import re

from tts_engine import contract

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as fh:
        return fh.read()


def test_the_licence_file_is_proprietary_and_names_the_owner():
    text = _read("LICENSE")
    assert "Aasem Emam" in text
    assert "2026" in text
    assert "All rights reserved" in text
    assert "proprietary" in text
    assert "WITHOUT WARRANTY" in text
    head = text.split("THIRD_PARTY.md")[0]
    for permissive in ("MIT License", "Apache License", "GNU", "BSD"):
        assert permissive not in head, permissive


def test_dependencies_are_listed_with_their_own_licences():
    text = _read("THIRD_PARTY.md")
    for package in ("edge-tts", "numpy", "aiohttp", "certifi", "tabulate",
                    "typing-extensions", "ffmpeg", "ffprobe"):
        assert package in text, package
    assert "LGPL-3.0-only" in text
    assert "GPL-3.0" in text
    assert "BSD-3-Clause" in text
    assert "commercial: false" in text or "not licensed for commercial" in text


def test_the_manifest_points_at_files_that_exist():
    manifest = contract.Engine(state_path="/tmp/never-written.json").manifest()
    licence = manifest["licence"]
    assert licence["id"] == "proprietary" and licence["path"] == "LICENSE"
    assert "Aasem Emam" in licence["copyright"] and "2026" in licence["copyright"]
    for key in ("path", "dependencies_file"):
        assert os.path.exists(os.path.join(ROOT, licence[key])), key
    assert licence["voices"][0]["commercial"] is False
    assert "swap the provider" in licence["voices"][0]["note"]


def test_the_listed_versions_are_the_installed_ones():
    text = _read("THIRD_PARTY.md")
    from importlib.metadata import version
    for name, package in (("edge-tts", "edge-tts"), ("numpy", "numpy"),
                          ("aiohttp", "aiohttp"), ("certifi", "certifi"),
                          ("tabulate", "tabulate"), ("typing-extensions", "typing-extensions")):
        assert re.search(re.escape(package) + r"\s*\|\s*" + re.escape(version(name)), text), package


def test_no_permissive_licence_file_sneaks_in():
    """A licence file under a name the pattern did not know is a licence nothing reviewed.

    `MIT.txt` and `Apache-2.0.txt` were caught by nothing: the pattern knew only names
    beginning licence, license, copying or copying, and the archive policy allows .txt as a
    data file, so a permissively licensed text file could sit at the root unreviewed.
    """
    known = re.compile(r"(?i)^(licen[cs]e|copying)(\.|$)")
    licence_by_another_name = re.compile(
        r"(?i)^(mit|apache|bsd|isc|gpl|lgpl|agpl|mpl|unlicense|cc0)([-.\d]|\.|$)")
    for name in os.listdir(ROOT):
        assert not known.match(name) or name == "LICENSE", name
        assert not licence_by_another_name.match(name), name
