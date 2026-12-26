"""Fitting speech into subtitle slots.

Each cue has a slot that ends where the next cue starts. Speech that is shorter
than its slot plays from the cue start; longer speech is time-compressed up to
`max_speed`; anything still too long is reported as overflow instead of silently
drifting across the video.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from .models import Cue, WordTiming

STATUS_OK = "ok"
STATUS_COMPRESSED = "compressed"
STATUS_OVERFLOW = "overflow"
STATUS_SKIPPED = "skipped_empty"
STATUS_FAILED = "failed"

MIN_SPEED, MAX_SPEED = 1.0, 4.0  # atempo's usable range for speech


@dataclass
class SyncOptions:
    max_speed: float = 1.6          # hardest time-compression allowed
    min_gap_ms: int = 40            # silence kept between two cues' speech
    start_mode: str = "cue_start"   # "cue_start" or "center" in the slot
    overflow_policy: str = "report"  # "report" or "shift" (push later cues)
    max_shift_ms: int = 1500        # cap for one shift, not for the whole file
    tail_ms: int = 250              # silence kept after the last cue

    def validate(self) -> None:
        if not MIN_SPEED <= self.max_speed <= MAX_SPEED:
            raise ValueError(f"max_speed must be between {MIN_SPEED} and {MAX_SPEED}, got {self.max_speed}")
        if self.min_gap_ms < 0:
            raise ValueError("min_gap_ms cannot be negative")
        if self.tail_ms < 0:
            raise ValueError("tail_ms cannot be negative")
        if self.max_shift_ms < 0:
            raise ValueError("max_shift_ms cannot be negative")
        if self.start_mode not in ("cue_start", "center"):
            raise ValueError(f"unknown start_mode {self.start_mode!r}")
        if self.overflow_policy not in ("report", "shift"):
            raise ValueError(f"unknown overflow_policy {self.overflow_policy!r}")


@dataclass
class CuePlan:
    cue: Cue
    natural_ms: int
    placed_start_ms: int
    rate: float
    speech_ms: int
    overflow_ms: int
    status: str
    words: List[WordTiming] = field(default_factory=list)
    audio_path: str = ""
    shift_ms: int = 0

    @property
    def placed_end_ms(self) -> int:
        return self.placed_start_ms + self.speech_ms

    def to_dict(self) -> dict:
        return {
            "index": self.cue.index,
            "start_ms": self.cue.start_ms,
            "end_ms": self.cue.end_ms,
            "text": self.cue.text,
            "natural_ms": self.natural_ms,
            "placed_start_ms": self.placed_start_ms,
            "placed_end_ms": self.placed_end_ms,
            "rate": round(self.rate, 4),
            "speech_ms": self.speech_ms,
            "overflow_ms": self.overflow_ms,
            "shift_ms": self.shift_ms,
            "status": self.status,
            "words": [{"text": w.text, "start_ms": w.start_ms, "duration_ms": w.duration_ms}
                      for w in self.words],
        }


def plan_placement(cues: List[Cue], naturals: Dict[int, int],
                   words: Optional[Dict[int, List[WordTiming]]] = None,
                   options: Optional[SyncOptions] = None,
                   total_ms: Optional[int] = None,
                   failed: Optional[Set[int]] = None) -> List[CuePlan]:
    opts = options or SyncOptions()
    opts.validate()
    words = words or {}
    failed = failed or set()
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.index))
    plans: List[CuePlan] = []
    shift = 0
    for pos, cue in enumerate(ordered):
        if cue.index in failed:
            plans.append(CuePlan(cue, 0, cue.start_ms, 1.0, 0, 0, STATUS_FAILED))
            continue
        natural = int(naturals.get(cue.index, 0) or 0)
        if natural <= 0:
            plans.append(CuePlan(cue, 0, cue.start_ms, 1.0, 0, 0, STATUS_SKIPPED))
            continue
        start = max(0, cue.start_ms + shift)
        if pos + 1 < len(ordered):
            limit = ordered[pos + 1].start_ms + shift - opts.min_gap_ms
        else:
            end_limit = total_ms if total_ms is not None else cue.end_ms + opts.tail_ms
            limit = end_limit - opts.min_gap_ms
        available = max(0, limit - start)
        if available <= 0:
            # a slot with no room at all still gets a bounded, reported attempt
            available = max(1, min(natural, cue.duration_ms))

        rate = 1.0
        if natural > available:
            rate = min(max(natural / available, 1.0), opts.max_speed)
        speech = int(round(natural / rate))
        overflow = max(0, speech - available)

        if overflow and opts.overflow_policy == "shift":
            # the budget is for the whole file: per-cue budgets let a dub drift
            # away from the picture one cue at a time with nothing to stop it
            room = max(0, opts.max_shift_ms - shift)
            added = min(overflow, room)
            shift += added
            overflow -= added

        if opts.start_mode == "center" and speech < available:
            start += (available - speech) // 2

        factor = 1.0 / rate
        scaled = [w.scaled(factor, start) for w in words.get(cue.index, [])]
        if overflow > 0:
            status = STATUS_OVERFLOW
        elif rate > 1.0:
            status = STATUS_COMPRESSED
        else:
            status = STATUS_OK
        plans.append(CuePlan(cue, natural, start, rate, speech, overflow, status, scaled,
                             shift_ms=shift))
    return plans


def retimed_cues(plans: List[CuePlan], min_gap_ms: int = 40) -> List[Cue]:
    """Cues rewritten to the timings the speech occupies.

    A cue never overlaps the next one. Speech that overflows its slot is cut at
    the next cue's start and the overflow stays in the report, because
    overlapping subtitles are unreadable. A cue that failed to synthesize keeps
    its own line at its original timing, so the text is never silently lost.
    Two cues that claim the same instant are pushed apart rather than shrunk to
    a millisecond.
    """
    entries = []
    for plan in plans:
        if plan.status == STATUS_SKIPPED:
            continue
        if plan.status == STATUS_FAILED:
            entries.append((plan.cue.start_ms, plan.cue.end_ms, plan.cue))
        elif plan.speech_ms > 0:
            entries.append((plan.placed_start_ms, plan.placed_end_ms, plan.cue))
    entries.sort(key=lambda e: e[0])
    out: List[Cue] = []
    previous_end = None
    for i, (start, end, cue) in enumerate(entries):
        if previous_end is not None and start < previous_end:
            shift = previous_end - start
            start, end = start + shift, end + shift
        if i + 1 < len(entries):
            limit = entries[i + 1][0] - min_gap_ms
            if limit > start:
                end = min(end, limit)
        if end <= start:
            end = start + 1
        out.append(Cue(index=cue.index, start_ms=start, end_ms=end, text=cue.text))
        previous_end = end
    return out


def find_overlaps(plans: List[CuePlan]) -> List[str]:
    spoken = [p for p in plans if p.speech_ms > 0]
    spoken.sort(key=lambda p: p.placed_start_ms)
    problems = []
    for a, b in zip(spoken, spoken[1:]):
        if b.placed_start_ms < a.placed_end_ms:
            problems.append(f"cue {a.cue.index} speech runs {a.placed_end_ms - b.placed_start_ms} ms "
                            f"into cue {b.cue.index}")
    return problems


def overlap_ms(plans: List[CuePlan]) -> int:
    spoken = [p for p in plans if p.speech_ms > 0]
    spoken.sort(key=lambda p: p.placed_start_ms)
    total = 0
    for a, b in zip(spoken, spoken[1:]):
        total += max(0, a.placed_end_ms - b.placed_start_ms)
    return total
