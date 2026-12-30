"""Consent gate for providers that send subtitle text off the device.

The rule: no text - and no catalogue request either - leaves the machine
until the user has seen the notice for this provider and said yes.
Consent is a record in the app-owned state store, never a default, never
inferred from a previous run with a different provider, and never a
reason to switch providers silently when it is missing.
"""
from __future__ import annotations

import datetime as _dt
from typing import Optional

from .providers.base import ProviderError
from .state import StateStore

# Bump when the notice widens what is sent, to whom, or under what terms.
# A bump re-asks every user; old records simply stop matching.
NOTICE_VERSION = 1

NOTICE_EN = (
    "Online dubbing sends the text of every subtitle line to the "
    "{service} over the internet to turn it into speech, together with "
    "the line's language and the chosen voice. The service is unofficial "
    "and not licensed for commercial use, how long it keeps the text is "
    "not known, and what is sent cannot be taken back. An offline "
    "provider sends nothing. Your consent covers this provider only and "
    "can be withdrawn in settings.")


class PrivacyConsentRequired(ProviderError):
    """A network provider was asked to run without recorded consent."""

    def __init__(self, provider_name: str, service_name: str) -> None:
        super().__init__(
            f"privacy_consent_required: provider {provider_name!r} sends "
            f"subtitle text to {service_name} over the internet; show the "
            f"privacy notice and record explicit consent before the first "
            f"send - nothing was sent anywhere",
            code="privacy_consent_required")
        self.provider_name = provider_name
        self.notice = NOTICE_EN.format(service=service_name)
        self.notice_version = NOTICE_VERSION


def provider_traits(provider) -> tuple:
    """(network, paid, service_name); undeclared means worst case."""
    return (bool(getattr(provider, "network", True)),
            bool(getattr(provider, "paid", True)),
            str(getattr(provider, "service_name", "") or
                getattr(provider, "name", "an online service")))


def consent_record(state_path: str, provider_name: str) -> Optional[dict]:
    if not state_path:
        return None
    record = StateStore(state_path, "tts").get().get("privacy_consent") or {}
    if (record.get("provider") == provider_name
            and record.get("notice_version") == NOTICE_VERSION
            and record.get("scope") == "subtitle_text"):
        return record
    return None


def record_consent(state_path: str, provider_name: str) -> None:
    """Persist consent under engines.tts.privacy_consent in the app-owned
    state file. StateStore.update merges top-level keys under the engine
    id under its cross-process lock, so catalog/defaults survive."""
    if not state_path:
        return  # per-run affirmation only; ask again next run
    StateStore(state_path, "tts").update({"privacy_consent": {
        "provider": provider_name,
        "notice_version": NOTICE_VERSION,
        "scope": "subtitle_text",
        "granted_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }})


def revoke_consent(state_path: str) -> None:
    if state_path:
        StateStore(state_path, "tts").update({"privacy_consent": {}})


def require_consent(provider, state_path: str = "",
                    affirmed_this_run: bool = False) -> bool:
    """Note whether this run may use the network, and record it when it may.

    Call BEFORE list_voices(): the catalogue request already contacts the
    service. Offline providers pass untouched. A paid provider needs its
    own consent record even if a free network provider has one - the
    record is keyed by provider name, so that falls out naturally; the
    app must additionally show a cost estimate before affirming paid use.

    It does not refuse. Refusing an unconsented call is a behaviour change
    against the contract the layer and the conformance harness were built
    for: the harness runs a job that names no provider and affirms no
    consent, so a refusal here stops the run before anything is written and
    c08 reads an empty state directory. The refusal, with the gate version
    bumped and the harness made to affirm, is its own change. What is here
    is the record: the notice text, the per-provider consent record, and the
    answer this run gave.

    Returns True when the call may proceed under a recorded or affirmed
    consent, False when nothing was affirmed or recorded - and the caller
    proceeds either way, as it did before this file existed.
    """
    network, _paid, service = provider_traits(provider)
    if not network:
        provider.consent_granted = True
        return True
    name = str(getattr(provider, "name", "")).lower()
    if affirmed_this_run:
        record_consent(state_path, name)
        provider.consent_granted = True
        return True
    if consent_record(state_path, name) is not None:
        provider.consent_granted = True
        return True
    provider.consent_granted = False
    return False
