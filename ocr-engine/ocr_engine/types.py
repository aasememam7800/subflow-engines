"""Plain data types passed between the engine's stages."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class BBox:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def area(self) -> int:
        return max(0, self.width) * max(0, self.height)

    def to_list(self) -> list[int]:
        return [self.left, self.top, self.width, self.height]

    @classmethod
    def union(cls, boxes: list["BBox"]) -> "BBox":
        if not boxes:
            return cls(0, 0, 0, 0)
        left = min(b.left for b in boxes)
        top = min(b.top for b in boxes)
        right = max(b.right for b in boxes)
        bottom = max(b.bottom for b in boxes)
        return cls(left, top, right - left, bottom - top)


@dataclass
class Word:
    text: str
    conf: float
    bbox: BBox

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "conf": round(self.conf, 1), "bbox": self.bbox.to_list()}


@dataclass
class Line:
    text: str
    conf: float
    bbox: BBox
    words: list[Word] = field(default_factory=list)
    direction: str = "ltr"

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "conf": round(self.conf, 1),
            "bbox": self.bbox.to_list(),
            "direction": self.direction,
            "words": [w.to_dict() for w in self.words],
        }


@dataclass
class Page:
    index: int
    width: int
    height: int
    text: str
    conf: float
    lines: list[Line] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "width": self.width,
            "height": self.height,
            "conf": round(self.conf, 1),
            "text": self.text,
            "lines": [ln.to_dict() for ln in self.lines],
            "meta": self.meta,
        }


@dataclass
class Cue:
    """One timed subtitle cue recovered from a video."""

    start: float
    end: float
    text: str
    conf: float = 0.0
    frames: int = 0

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
            "conf": round(self.conf, 1),
            "frames": self.frames,
        }


@dataclass
class OcrResult:
    source: str
    kind: str  # "image" | "pdf" | "video"
    lang: str
    text: str
    pages: list[Page] = field(default_factory=list)
    cues: list[Cue] = field(default_factory=list)
    engine: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def conf(self) -> float:
        if self.pages:
            return sum(p.conf for p in self.pages) / len(self.pages)
        if self.cues:
            return sum(c.conf for c in self.cues) / len(self.cues)
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "source": self.source,
            "kind": self.kind,
            "lang": self.lang,
            "engine": self.engine,
            "elapsed_ms": self.elapsed_ms,
            "conf": round(self.conf, 1),
            "text": self.text,
            "pages": [p.to_dict() for p in self.pages],
            "warnings": self.warnings,
        }
        if self.kind == "video":
            out["cues"] = [c.to_dict() for c in self.cues]
        return out
