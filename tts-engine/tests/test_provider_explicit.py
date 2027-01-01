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


def test_capabilities_offline_needs_no_provider_but_live_does(tmp_path):
    from tts_engine import contract
    engine = contract.Engine(state_path=str(tmp_path / "state.json"))
    caps = engine.capabilities(live=False)
    # Capabilities declare every language, proven marked per language;
    # operations still offer only the proven nine as dub targets.
    assert [row["tag"] for row in caps["languages"]] == \
        [tag for tag, _, _ in contract.DECLARED_LANGUAGES]
    assert [row["tag"] for row in caps["languages"] if row["proven"]] == \
        [tag for tag, _ in contract.PROVEN_LANGUAGES]
    with pytest.raises(ProviderError) as err:
        engine.capabilities(live=True)
    assert err.value.code == "provider_not_specified"


def test_capabilities_live_edge_without_consent_refuses(tmp_path):
    from tts_engine import contract
    engine = contract.Engine(state_path=str(tmp_path / "state.json"),
                             provider_name="edge")
    with pytest.raises(ProviderError) as err:
        engine.capabilities(live=True)
    assert err.value.code == "privacy_consent_required"
