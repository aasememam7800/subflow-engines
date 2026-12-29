"""The contract every speech provider implements."""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from typing import List

from ..models import SynthResult, Voice


class ProviderError(RuntimeError):
    """Raised when a provider cannot list voices or synthesize.

    `code` is the stable machine-readable refusal name the app localises;
    the message is the human fallback. Codes used by the merge gate:
    provider_not_specified, provider_unknown, provider_mismatch,
    privacy_consent_required (patch 02).
    """

    def __init__(self, message: str, code: str = "provider_failed") -> None:
        super().__init__(message)
        self.code = code


class Cancelled(RuntimeError):
    """The caller asked the run to stop while a request was in flight."""


class TTSProvider(ABC):
    """A source of speech.

    Providers synthesize at their natural pace. Fitting speech into a subtitle
    slot is the synchroniser's job, not the provider's, so every provider is
    interchangeable for timing purposes.

    Retrying and pacing belong to the adapter, because only it knows what its
    service does when it is pushed: which errors are worth another attempt, what
    a refusal looks like, and how long to wait. The engine calls
    `synthesize_with_retry`, so an adapter that needs none of this inherits the
    single-attempt default.
    """

    name = "base"
    audio_ext = ".mp3"

    # Privacy/cost declaration the consent gate reads. Defaults are the
    # worst case on purpose: an adapter that forgets to declare is treated
    # as network+paid and gated, never waved through.
    network = True
    paid = True
    service_name = ""
    consent_granted = False   # set only by privacy.require_consent()

    # What this adapter knows about its own service. An adapter that declares a
    # rate is paced to it; the engine never invents a rate of its own.
    retry_attempts = 1                 # total attempts for one request
    retry_delays = (0.0,)              # seconds to wait before attempt 2, 3, ...
    rate_limit_backoff_s = 2.0         # the run pauses this long when the provider refuses
    requests_per_second = 0.0          # the provider's quota, when it has one
    min_interval_s = 0.0               # the same rate expressed as a gap between requests
    cooldown = None                    # the run's shared refusal cooldown, set by the engine
    cancel_check = None                # the run's cancel hook, set by the engine

    @abstractmethod
    async def list_voices(self) -> List[Voice]:
        ...

    def locale_of(self, voice: str) -> str:
        """The locale of a voice, when the provider knows it without a lookup."""
        return ""

    @abstractmethod
    async def synthesize(self, text: str, voice: str, out_path: str) -> SynthResult:
        """Write audio for `text` to out_path and report its duration and word boundaries."""
        ...

    def retryable(self, exc: Exception) -> bool:
        """Whether a failed request is worth another attempt.

        A refusal is worth another attempt; a fault in the request is not. An
        adapter that knows better overrides this.
        """
        return self.is_rate_limit(exc)

    def is_rate_limit(self, exc: Exception) -> bool:
        """Whether the provider refused because of pacing, not because of the request."""
        return False

    def declared_interval_s(self) -> float:
        """The gap this adapter wants between request starts, from its own quota."""
        if self.requests_per_second and self.requests_per_second > 0:
            return 1.0 / float(self.requests_per_second)
        return max(0.0, float(self.min_interval_s))

    async def pace(self) -> None:
        """Space this request from the previous one, and honour the run's cooldown.

        Retries go through here too, so a burst never happens on the retry path
        either. Concurrency alone does not pace anything: twenty requests that
        each take 50 ms still all leave inside a quarter of a second.
        """
        interval = self.declared_interval_s()
        if interval > 0:
            lock = getattr(self, "_pace_lock", None)
            if lock is None:
                lock = self._pace_lock = asyncio.Lock()
                self._pace_last = 0.0
            async with lock:
                wait = self._pace_last + interval - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                self._pace_last = time.monotonic()
        if self.cancel_check is not None and self.cancel_check():
            raise Cancelled("cancelled between provider requests")
        if self.cooldown is not None:
            await self.cooldown.wait()

    async def synthesize_with_retry(self, text: str, voice: str,
                                    out_path: str) -> SynthResult:
        attempts = max(1, int(self.retry_attempts))
        last: Exception = ProviderError("no attempt was made")
        for attempt in range(attempts):
            await self.pace()
            try:
                return await self.synthesize(text, voice, out_path)
            except Exception as exc:
                last = exc
                if self.is_rate_limit(exc) and self.cooldown is not None:
                    await self.cooldown.trip(self.rate_limit_backoff_s)
                if attempt + 1 >= attempts or not self.retryable(exc):
                    raise
                delay = self.retry_delays[min(attempt, len(self.retry_delays) - 1)]
                if delay:
                    await asyncio.sleep(delay)
        raise last


class Cooldown:
    """A pause every request in one run observes, so a refusal slows the run.

    When a provider refuses because it is being pushed, the right response is to
    stop pushing for a moment: not to fail the cues around the refused one, and
    not to keep hammering while one task sleeps on its own.
    """

    def __init__(self) -> None:
        self._until = 0.0
        self._lock = asyncio.Lock()
        self.trips = 0

    async def wait(self) -> None:
        while True:
            remaining = self._until - time.monotonic()
            if remaining <= 0:
                return
            await asyncio.sleep(min(remaining, 1.0))

    async def trip(self, seconds: float) -> None:
        async with self._lock:
            self._until = max(self._until, time.monotonic() + max(0.0, float(seconds)))
            self.trips += 1
