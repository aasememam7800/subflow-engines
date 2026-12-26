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

_CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".cache")


class EdgeProvider(TTSProvider):
    name = "edge"
    audio_ext = ".mp3"

    def __init__(self, cache_dir: str = _CACHE, retries: int = 3, timeout_s: float = 40.0):
        self.cache_dir = cache_dir
        self.retries = retries
        self.timeout_s = timeout_s
        self._voices: Optional[List[Voice]] = None

    def _cache_file(self) -> str:
        return os.path.join(self.cache_dir, "edge_voices.json")

    async def list_voices(self) -> List[Voice]:
        if self._voices is not None:
            return self._voices
        raw = None
        try:
            raw = await asyncio.wait_for(edge_tts.list_voices(), timeout=self.timeout_s)
        except Exception:
            path = self._cache_file()
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
        if raw is None:
            raise ProviderError("could not list Edge voices and no cached list exists")
        os.makedirs(self.cache_dir, exist_ok=True)
        try:
            with open(self._cache_file(), "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
        except OSError:
            pass
        self._voices = [Voice(short_name=v.get("ShortName", ""),
                              locale=v.get("Locale", ""),
                              gender=v.get("Gender", ""),
                              display_name=v.get("FriendlyName", "") or v.get("ShortName", ""),
                              provider=self.name) for v in raw if v.get("ShortName")]
        return self._voices

    async def synthesize(self, text: str, voice: str, out_path: str) -> SynthResult:
        if not text.strip():
            raise ValueError("cannot synthesize empty text")
        last_error: Optional[Exception] = None
        for attempt in range(self.retries):
            try:
                words: List[WordTiming] = []
                os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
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
            except Exception as exc:  # network hiccups, throttling
                last_error = exc
                await asyncio.sleep(0.6 * (attempt + 1))
        raise ProviderError(f"Edge synthesis failed after {self.retries} attempts: {last_error}")
