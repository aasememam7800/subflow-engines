"""A deterministic offline provider used for tests and for wiring checks.

It does not speak: it writes a steady 220 Hz tone whose length is a fixed
function of the text, with word boundaries spread across it. Because it is
exact and offline, the timing tests can assert sample-level expectations.
"""
from __future__ import annotations

import asyncio
import os
from typing import List

import numpy as np

from .. import audio
from ..models import SynthResult, Voice, WordTiming
from .base import TTSProvider


class ToneProvider(TTSProvider):
    name = "tone"
    audio_ext = ".wav"
    network = False
    paid = False
    service_name = "offline tone provider (test double)"

    def __init__(self, chars_per_second: float = 15.0, lead_ms: int = 60, sr: int = audio.SR):
        self.cps = chars_per_second
        self.lead_ms = lead_ms
        self.sr = sr

    async def list_voices(self) -> List[Voice]:
        return [
            Voice("tone-ar", "ar-EG", "Female", "Tone (Arabic test voice)", self.name),
            Voice("tone-en", "en-US", "Male", "Tone (English test voice)", self.name),
        ]

    def locale_of(self, voice: str) -> str:
        return {"tone-ar": "ar-EG", "tone-en": "en-US"}.get(voice, "")

    def duration_ms(self, text: str) -> int:
        return self.lead_ms + int(round(len(text.strip()) * 1000.0 / self.cps))

    def words(self, text: str, total_ms: int) -> List[WordTiming]:
        parts = [w for w in text.split() if w]
        if not parts:
            return []
        weights = [len(w) + 1 for w in parts]
        span = max(1, total_ms - self.lead_ms)
        total_w = float(sum(weights))
        out: List[WordTiming] = []
        cursor = float(self.lead_ms)
        for word, weight in zip(parts, weights):
            dur = span * weight / total_w
            out.append(WordTiming(word, int(round(cursor)), max(1, int(round(dur)))))
            cursor += dur
        return out

    async def synthesize(self, text: str, voice: str, out_path: str) -> SynthResult:
        if not text.strip():
            raise ValueError("cannot synthesize empty text")
        await asyncio.sleep(0)  # keep the interface async without slowing tests
        dur = self.duration_ms(text)
        n = int(self.sr * dur / 1000)
        t = np.arange(n, dtype=np.float64) / self.sr
        tone = 0.18 * np.sin(2 * np.pi * 220.0 * t)
        pcm = (tone * 32767).astype(np.int16)
        pcm = audio.fade(pcm, self.sr, 10, 20)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        audio.write_wav(out_path, pcm, self.sr)
        return SynthResult(audio_path=out_path, duration_ms=audio.probe_duration_ms(out_path),
                           words=self.words(text, dur), provider=self.name, voice=voice)
