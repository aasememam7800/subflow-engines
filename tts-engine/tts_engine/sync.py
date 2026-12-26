"""Fitting speech into subtitle slots.

Each cue has a slot (its own start to the next cue's start). Speech that is
shorter than its slot simply plays from the cue start; speech that is longer is
time-compressed up to `max_speed`; speech still longer than that is reported as
overflow instead of being allowed to silently drift across the video.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .models import Cue, WordTiming

STATUS_OK = "ok"
STATUS_COMPRESSED = "compressed"
STATUS_OVERFLOW = "overflow"
STATUS_SKIPPED = "skipped_empty"


@dataclass
class SyncOptions:
    max_speed: float = 1.6          # hardest time-compression allowed
    min_gap_ms: int = 40            # silence kept between two cues' speech
    start_mode: str = "cue_start"   # "cue_start" or "center" in the slot
    overflow_policy: str = "report"  # "report" or "shift" (push later cues)
    max_shift_ms: int = 1500        # cap for the "shift" policy
    tail_ms: int = 250              # silence kept after the last cue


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
            "status": self.status,
            "words": [{"text": w.text, "start_ms": w.start_ms, "duration_ms": w.duration_ms}
                      for w in self.words],
        }


def plan_placement(cues: List[Cue], naturals: Dict[int, int],
                   words: Optional[Dict[int, List[WordTiming]]] = None,
                   options: Optional[SyncOptions] = None,
                   total_ms: Optional[int] = None) -> List[CuePlan]:
    opts = options or SyncOptions()
    words = words or {}
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.index))
    plans: List[CuePlan] = []
    shift = 0
    for pos, cue in enumerate(ordered):
        natural = int(naturals.get(cue.index, 0) or 0)
        if natural <= 0:
            plans.append(CuePlan(cue, 0, cue.start_ms, 1.0, 0, 0, STATUS_SKIPPED))
            continue
        start = max(0, cue.start_ms + shift)
        if pos + 1 < len(ordered):
            limit = ordered[pos + 1].start_ms + shift - opts.min_gap_ms
        else:
            # the last cue is bounded by the end of the video, not by its own length
            end_limit = total_ms if total_ms is not None else cue.end_ms + opts.tail_ms
            limit = end_limit - opts.min_gap_ms
        available = max(0, limit - start)

        rate = 1.0
        if natural > available:
            rate = natural / available if available > 0 else opts.max_speed
            rate = min(max(rate, 1.0), max(1.0, opts.max_speed))
        speech = int(round(natural / rate))
        overflow = max(0, speech - available)

        if overflow and opts.overflow_policy == "shift":
            room = max(0, opts.max_shift_ms - shift)
            added = min(overflow, room)
            shift += added
            overflow -= added

        if opts.start_mode == "center" and speech < available:
            start += (available - speech) // 2

        factor = 1.0 / rate
        scaled = [w.scaled(factor, start) for w in words.get(cue.index, [])]
        if rate > 1.0 and overflow == 0:
            status = STATUS_COMPRESSED
        elif overflow > 0:
            status = STATUS_OVERFLOW
        else:
            status = STATUS_OK
        plans.append(CuePlan(cue, natural, start, rate, speech, overflow, status, scaled))
    return plans


def retimed_cues(plans: List[CuePlan], min_gap_ms: int = 40) -> List[Cue]:
    """Cues rewritten to the timings the speech actually occupies.

    A cue never overlaps the next one: when speech overflows its slot the
    subtitle is cut at the next cue's start and the overflow stays in the
    report, because overlapping subtitles are unreadable.
    """
    spoken = [p for p in plans if p.status != STATUS_SKIPPED and p.speech_ms > 0]
    out = []
    for i, plan in enumerate(spoken):
        end = plan.placed_end_ms
        if i + 1 < len(spoken):
            end = min(end, spoken[i + 1].placed_start_ms - min_gap_ms)
        out.append(Cue(index=plan.cue.index, start_ms=plan.placed_start_ms,
                       end_ms=max(plan.placed_start_ms + 1, end), text=plan.cue.text))
    return out


def find_overlaps(plans: List[CuePlan]) -> List[str]:
    spoken = [p for p in plans if p.speech_ms > 0]
    spoken.sort(key=lambda p: p.placed_start_ms)
    problems = []
    for a, b in zip(spoken, spoken[1:]):
        if b.placed_start_ms < a.placed_end_ms:
            problems.append(f"cue {a.cue.index} speech runs {a.placed_end_ms - b.placed_start_ms} ms into cue {b.cue.index}")
    return problems
