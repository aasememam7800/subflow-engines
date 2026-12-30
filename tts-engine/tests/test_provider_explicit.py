"""Merge gate: no provider is ever chosen for the caller.

Edge is an online, unofficial service; reaching it must be a visible
choice. These tests need no network and no ffmpeg: every refusal lands
before a provider is built or a voice list is fetched.
"""
import pytest

from tts_engine import api
from tts_engine.api import DubRequest, dub
from tts_engine.providers import get_provider
from tts_engine.providers.base import ProviderError
from tts_engine.providers.tone import ToneProvider


def _request(**kw):
    base = dict(subtitles="in.srt", out_dir="out", languages=["ar"])
    base.update(kw)
    return DubRequest(**base)


def test_unknown_provider_is_refused_without_substitution():
    """An unknown name is refused, and no other provider is substituted.

    The wording here is main's ("unknown provider: ..."), not the branch's
    "provider_unknown" code: the branch's no-default rule is not part of this
    re-cut, and with the default back the refusal path is main's."""
    with pytest.raises(ProviderError) as err:
        get_provider("no-such-provider")
    assert "unknown provider" in str(err.value)


def test_injected_provider_must_match_the_named_one():
    with pytest.raises(ProviderError) as err:
        dub(_request(provider="edge"), provider=ToneProvider())
    assert err.value.code == "provider_mismatch"


def test_cli_online_consent_flag_affirms_before_the_catalogue(monkeypatch, capsys):
    from tts_engine import cli

    class FakeOnline:
        name = "edge"
        network = True
        paid = False
        service_name = "a fake online service"
        consent_granted = False

        async def list_voices(self):
            assert self.consent_granted, "catalogue fetched before consent"
            return []

    fake = FakeOnline()
    monkeypatch.setattr(cli, "get_provider", lambda name, **kw: fake)
    monkeypatch.delenv("ENGINE_STATE_DIR", raising=False)
    monkeypatch.delenv("INSTINCT_ENGINE_STATE", raising=False)
    assert cli.main(["voices", "--provider", "edge", "--online-consent"]) == 0
    assert fake.consent_granted is True
    assert "0 voice(s) from edge" in capsys.readouterr().out


