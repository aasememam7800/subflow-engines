"""Microsoft Edge neural voices through the `edge-tts` package (needs internet)."""
from __future__ import annotations

import asyncio
import json
import os
from typing import List, Optional

import edge_tts

from .. import audio
from ..models import SynthResult, Voice, WordTiming
from .base import ProviderError, TTSProvider

def _remove_partial(path: str) -> None:
    """An incomplete clip is never left behind for the next attempt to read."""
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cache_dir_beside_state(state_path: str) -> str:
    """Where the voice catalogue may be cached: a named directory under state.

    Never anywhere inside the engine's own package. A run that writes into its
    own install changes the code underneath a running app: the layer that loads
    engines fingerprints each package and refuses one that changed, and a
    read-only install (a wheel in site-packages, a container with the code
    mounted) fails outright. If the state root would put the cache inside the
    package, the engine keeps no cache rather than writing there.
    """
    if not state_path:
        return ""
    candidate = os.path.join(os.path.dirname(os.path.abspath(state_path)), "voice-cache")
    if _inside_package(candidate):
        return ""
    return candidate


def _inside_package(path: str) -> bool:
    try:
        return os.path.commonpath([os.path.abspath(path), PACKAGE_DIR]) == PACKAGE_DIR
    except ValueError:
        return False


class EdgeProvider(TTSProvider):
    name = "edge"
    audio_ext = ".mp3"
    network = True
    paid = False   # no key, no charge - and no commercial licence either
    service_name = "Microsoft Edge online voice service (via edge-tts)"

    # this service throttles rather than refusing outright, so a request is
    # worth three attempts with growing gaps, and a refusal slows the whole run
    retry_attempts = 3
    retry_delays = (0.6, 1.2, 1.8)
    rate_limit_backoff_s = 2.0

    def __init__(self, cache_dir: str = None, retries: int = None, timeout_s: float = 40.0):
        # No cache directory by default: a provider that has not been given a
        # place to keep state keeps none, rather than choosing one for itself.
        self.cache_dir = cache_dir or ""
        self.retries = retries or self.retry_attempts
        self.retry_attempts = max(1, int(self.retries))
        self.timeout_s = timeout_s
        self._voices: Optional[List[Voice]] = None

    def retryable(self, exc: Exception) -> bool:
        if isinstance(exc, ValueError):
            return False          # empty text: the request itself is wrong
        return True

    def is_rate_limit(self, exc: Exception) -> bool:
        text = f"{type(exc).__name__}: {exc}".lower()
        return any(token in text for token in ("429", "too many requests", "rate limit",
                                               "throttl", "quota"))

    def _cache_file(self) -> str:
        if not self.cache_dir:
            return ""
        return os.path.join(self.cache_dir, "edge_voices.json")

    def _read_cache(self):
        path = self._cache_file()
        if not path:
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _write_cache(self, raw) -> None:
        """Best effort: a cache that cannot be written costs a re-fetch, not a run."""
        path = self._cache_file()
        if not path:
            return
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
        except OSError:
            pass

    def _require_consent(self) -> None:
        # The consent question is recorded, not enforced, in this cut: refusing
        # an unaffirmed call is a behaviour change that needs the gate bumped and
        # the conformance harness made to affirm, and that is its own change.
        # What remains here is the hook, so a caller that bypasses api/contract
        # still passes through one place when the refusal does land.
        return None

    async def list_voices(self) -> List[Voice]:
        self._require_consent()
        if self._voices is not None:
            return self._voices
        raw = None
        try:
            raw = await asyncio.wait_for(edge_tts.list_voices(), timeout=self.timeout_s)
        except Exception:
            raw = self._read_cache()
        if raw is None:
            raise ProviderError("could not list Edge voices and no cached list exists")
        self._write_cache(raw)
        self._voices = [Voice(short_name=v.get("ShortName", ""),
                              locale=v.get("Locale", ""),
                              gender=v.get("Gender", ""),
                              display_name=v.get("FriendlyName", "") or v.get("ShortName", ""),
                              provider=self.name) for v in raw if v.get("ShortName")]
        return self._voices

    def locale_of(self, voice: str) -> str:
        for candidate in (self._voices or []):
            if candidate.short_name == voice:
                return candidate.locale
        parts = voice.split("-")
        return "-".join(parts[:2]) if len(parts) >= 2 else ""

    async def synthesize(self, text: str, voice: str, out_path: str) -> SynthResult:
        """Speak one line, with the whole exchange bounded by `timeout_s`.

        The timeout covers the stream, not just the connection: a service that
        answers and then stops sending would otherwise hold a cue forever, and
        the retry path would never fire because nothing raised. A timed-out
        attempt deletes its partial file, and is retryable like any other
        refusal; a bad request (empty text) is not retried at all.
        """
        self._require_consent()
        if not text.strip():
            raise ValueError("cannot synthesize empty text")
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        try:
            return await asyncio.wait_for(self._stream(text, voice, out_path),
                                          timeout=self.timeout_s)
        except asyncio.TimeoutError:
            _remove_partial(out_path)
            raise ProviderError(
                f"the voice service did not finish within {self.timeout_s:g} s") from None
        except Exception:
            _remove_partial(out_path)
            raise

    async def _stream(self, text: str, voice: str, out_path: str) -> SynthResult:
        words: List[WordTiming] = []
        communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary")
        with open(out_path, "wb") as fh:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    fh.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    words.append(WordTiming(
                        text=chunk.get("text", ""),
                        start_ms=int(round(chunk.get("offset", 0) / 10000)),
                        duration_ms=max(1, int(round(chunk.get("duration", 0) / 10000))),
                    ))
        dur = audio.probe_duration_ms(out_path)
        if dur <= 0:
            raise ProviderError("Edge returned no audio")
        if words and words[-1].start_ms > dur:
            words = [w for w in words if w.start_ms < dur]
        return SynthResult(audio_path=out_path, duration_ms=dur, words=words,
                           provider=self.name, voice=voice)
