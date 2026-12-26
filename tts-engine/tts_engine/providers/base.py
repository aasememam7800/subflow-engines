"""The contract every speech provider implements."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from ..models import SynthResult, Voice


class ProviderError(RuntimeError):
    """Raised when a provider cannot list voices or synthesize."""


class TTSProvider(ABC):
    """A source of speech.

    Providers synthesize at their natural pace. Fitting speech into a subtitle
    slot is the synchroniser's job, not the provider's, so every provider is
    interchangeable for timing purposes.
    """

    name = "base"

    @abstractmethod
    async def list_voices(self) -> List[Voice]:
        ...

    @abstractmethod
    async def synthesize(self, text: str, voice: str, out_path: str) -> SynthResult:
        """Write audio for `text` to out_path and report its duration and word boundaries."""
        ...
