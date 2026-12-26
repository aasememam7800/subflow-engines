"""Data types shared by the TTS engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass(frozen=True)
class Voice:
    """One selectable voice, provider independent."""
    short_name: str
    locale: str
    gender: str = ""
    display_name: str = ""
    provider: str = ""

    @property
    def language(self) -> str:
        return self.locale.split("-")[0].lower()

    def to_dict(self) -> dict:
        return {
            "short_name": self.short_name,
            "locale": self.locale,
            "language": self.language,
            "gender": self.gender,
            "display_name": self.display_name or self.short_name,
            "provider": self.provider,
        }


@dataclass
class Cue:
    """One subtitle cue, times in milliseconds from the start of the video."""
    index: int
    start_ms: int
    end_ms: int
    text: str

    @property
    def duration_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)


@dataclass
class WordTiming:
    """A word boundary reported by the speech provider, relative to its clip."""
    text: str
    start_ms: int
    duration_ms: int

    def scaled(self, factor: float, offset_ms: int) -> "WordTiming":
        return WordTiming(
            text=self.text,
            start_ms=offset_ms + int(round(self.start_ms * factor)),
            duration_ms=max(1, int(round(self.duration_ms * factor))),
        )


@dataclass
class SynthResult:
    """What a provider returns for one piece of text."""
    audio_path: str
    duration_ms: int
    words: List[WordTiming] = field(default_factory=list)
    provider: str = ""
    voice: str = ""
