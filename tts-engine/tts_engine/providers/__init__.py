from .base import TTSProvider, ProviderError
from .tone import ToneProvider
from .edge import EdgeProvider

__all__ = ["TTSProvider", "ProviderError", "ToneProvider", "EdgeProvider"]


def get_provider(name: str, **kwargs) -> TTSProvider:
    # No default lives here either: an empty name is a refusal, not Edge.
    # This is the layer every entry point funnels through, so the rule
    # "explicit provider or nothing" is enforced once, for all of them.
    name = str(name or "").strip().lower()
    if not name:
        raise ProviderError(
            "provider_not_specified: choose a voice provider explicitly "
            "(for example 'edge' for the online Edge service, or an "
            "offline provider); no provider was chosen and none will be "
            "selected for you - nothing was sent anywhere",
            code="provider_not_specified")
    if name == "edge":
        return EdgeProvider(**kwargs)
    if name == "tone":
        return ToneProvider(**kwargs)
    raise ProviderError(
        f"provider_unknown: unknown provider {name!r} (known: edge, tone); "
        f"no other provider was substituted",
        code="provider_unknown")
