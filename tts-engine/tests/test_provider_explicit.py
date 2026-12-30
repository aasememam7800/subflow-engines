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


def test_clips_are_dropped_unless_kept_explicitly():
    from tts_engine.dub import DubOptions
    assert _request().keep_clips is False
    assert DubOptions(voice="v", out_dir="out").keep_clips is False


def test_cli_edge_without_consent_refuses_and_shows_the_notice(capsys, monkeypatch):
    # No state path may leak a recorded consent into this test.
    monkeypatch.delenv("ENGINE_STATE_DIR", raising=False)
    monkeypatch.delenv("INSTINCT_ENGINE_STATE", raising=False)
    from tts_engine import cli
    for argv in (["voices", "--provider", "edge"],
                 ["dub", "--srt", "in.srt", "--out", "out", "--lang", "en",
                  "--provider", "edge"]):
        assert cli.main(argv) == 2
        err = capsys.readouterr().err
        assert "privacy_consent_required" in err
        assert "sends the text of every subtitle line" in err
        assert "--online-consent" in err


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


def test_capabilities_live_edge_without_consent_refuses(tmp_path):
    from tts_engine import contract
    engine = contract.Engine(state_path=str(tmp_path / "state.json"),
                             provider_name="edge")
    with pytest.raises(ProviderError) as err:
        engine.capabilities(live=True)
    assert err.value.code == "privacy_consent_required"
