"""The product name and the sentences live in one place, and only there."""

from __future__ import annotations

import os
import re

import pytest

from engine_link import DEFAULT_SENTENCES, Brand

PACKAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "engine_link")
SAY = re.compile(r'(?:say|maybe|template)\(\s*"([a-z][a-z0-9_.\[\]]*)"')


def source_files():
    for name in sorted(os.listdir(PACKAGE)):
        if name.endswith(".py"):
            yield name, open(os.path.join(PACKAGE, name), encoding="utf-8").read()


def test_every_sentence_a_module_asks_for_exists():
    missing = []
    for name, text in source_files():
        for key in SAY.findall(text):
            if key not in DEFAULT_SENTENCES:
                missing.append(f"{name}: {key}")
    assert not missing, "sentences used but not defined: " + ", ".join(missing)


def test_the_product_name_is_not_hardcoded_in_the_layer():
    # The runner is the app's stand-in and may name the product; the layer may not.
    banned = ("Sardoon", "SubFlow")
    offenders = []
    for name, text in source_files():
        if name == "runner.py":
            continue
        for word in banned:
            if word in text:
                offenders.append(f"{name}: {word}")
    assert not offenders, offenders


def test_the_name_is_injected_everywhere_it_appears():
    brand = Brand("Zubda")
    sentence = brand.say("engine.loaded", label="the voice engine", version="1.0")
    assert "Zubda" in sentence
    assert "Sardoon" not in sentence


def test_the_app_may_replace_any_sentence():
    brand = Brand("Zubda", {"engine.loaded": "{product} hat {label} geladen."})
    assert brand.say("engine.loaded", label="die Stimme", version="1") == \
        "Zubda hat die Stimme geladen."
    # an untouched key still falls back to the default table
    assert "Zubda" in brand.say("route.refused", reason="nothing can")


def test_a_sentence_with_a_missing_value_raises_rather_than_shipping_a_hole():
    brand = Brand("Zubda")
    with pytest.raises(KeyError):
        brand.say("engine.loaded", version="1")


def test_a_missing_key_raises():
    brand = Brand("Zubda")
    with pytest.raises(KeyError):
        brand.say("no.such.sentence")


def test_an_empty_product_name_is_refused():
    with pytest.raises(ValueError):
        Brand("   ")
