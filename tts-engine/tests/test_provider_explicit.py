"""Merge gate: no provider is ever chosen for the caller.

Edge is an online, unofficial service; reaching it must be a visible
choice. These tests need no network and no ffmpeg: every refusal lands
before a provider is built or a voice list is fetched.
"""
import pytest

from tts_engine import api
from tts_engine.api import DubRequest, ProviderNotSpecifiedError, dub
from tts_engine.providers import get_provider
from tts_engine.providers.base import ProviderError
from tts_engine.providers.tone import ToneProvider


def _request(**kw):
    base = dict(subtitles="in.srt", out_dir="out", languages=["ar"])
    base.update(kw)
    return DubRequest(**base)


def test_no_default_provider_on_the_request():
    assert _request().provider == ""


def test_dub_without_a_provider_refuses_before_building_one(monkeypatch):
    def explode(name, **kw):
        raise AssertionError(f"get_provider({name!r}) must not be called")

    monkeypatch.setattr(api, "get_provider", explode)
    with pytest.raises(ProviderNotSpecifiedError) as err:
        dub(_request())
    assert err.value.code == "provider_not_specified"
    assert "nothing was sent anywhere" in str(err.value)


def test_empty_provider_name_is_a_refusal_not_edge():
    for name in ("", "   ", None):
        with pytest.raises(ProviderError) as err:
            get_provider(name)
        assert err.value.code == "provider_not_specified"


def test_unknown_provider_is_refused_without_substitution():
    with pytest.raises(ProviderError) as err:
        get_provider("no-such-provider")
    assert err.value.code == "provider_unknown"


def test_injected_provider_must_match_the_named_one():
    with pytest.raises(ProviderError) as err:
        dub(_request(provider="edge"), provider=ToneProvider())
    assert err.value.code == "provider_mismatch"
