from .base import TTSProvider, ProviderError
from .tone import ToneProvider
from .edge import EdgeProvider

__all__ = ["TTSProvider", "ProviderError", "ToneProvider", "EdgeProvider"]


def get_provider(name: str, **kwargs) -> TTSProvider:
    name = (name or "edge").lower()
    if name == "edge":
        return EdgeProvider(**kwargs)
    if name == "tone":
        return ToneProvider(**kwargs)
    raise ProviderError(f"unknown provider: {name} (known: edge, tone)")
