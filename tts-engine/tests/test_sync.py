from tts_engine.models import Cue, WordTiming
from tts_engine.sync import (STATUS_COMPRESSED, STATUS_OK, STATUS_OVERFLOW,
                             STATUS_SKIPPED, SyncOptions, find_overlaps,
                             plan_placement, retimed_cues)


def cue(i, start, end, text="x"):
    return Cue(i, start, end, text)


def test_speech_that_fits_plays_from_the_cue_start():
    plans = plan_placement([cue(1, 0, 2000), cue(2, 5000, 6000)], {1: 2000, 2: 1000})
    assert plans[0].rate == 1.0 and plans[0].status == STATUS_OK
    assert plans[0].placed_start_ms == 0 and plans[0].speech_ms == 2000
    assert plans[1].placed_start_ms == 5000


def test_long_speech_is_compressed_to_the_slot():
    plans = plan_placement([cue(1, 0, 1000), cue(2, 1400, 2000)], {1: 2000, 2: 500})
    p = plans[0]
    assert p.status == STATUS_COMPRESSED
    assert p.overflow_ms == 0
    assert abs(p.rate - 2000 / 1360) < 1e-6
    assert p.speech_ms == 1360
    assert p.placed_end_ms == 1360 <= 1400 - 40


def test_compression_stops_at_max_speed_and_reports_overflow():
    plans = plan_placement([cue(1, 0, 1000), cue(2, 1200, 2000)], {1: 2000, 2: 500})
    p = plans[0]
    assert p.status == STATUS_OVERFLOW
    assert p.rate == 1.6
    assert p.speech_ms == 1250
    assert p.overflow_ms == 90


def test_min_gap_is_kept_between_speech_and_the_next_cue():
    plans = plan_placement([cue(1, 0, 1000), cue(2, 2040, 3000)], {1: 2000, 2: 500},
                           options=SyncOptions(min_gap_ms=40))
    assert plans[0].rate == 1.0 and plans[0].status == STATUS_OK


def test_center_mode_centres_short_speech_in_the_slot():
    plans = plan_placement([cue(1, 0, 1000), cue(2, 3000, 3500)], {1: 1000, 2: 500},
                           options=SyncOptions(start_mode="center"))
    assert plans[0].placed_start_ms == 980
    assert plans[0].placed_end_ms == 1980


def test_empty_cue_is_skipped():
    plans = plan_placement([cue(1, 0, 1000, "")], {1: 0})
    assert plans[0].status == STATUS_SKIPPED and plans[0].speech_ms == 0


def test_last_cue_is_bounded_by_the_track_length():
    plans = plan_placement([cue(1, 0, 1000)], {1: 5000}, total_ms=4000)
    p = plans[0]
    assert p.status == STATUS_COMPRESSED
    assert p.placed_end_ms <= 4000


def test_shift_policy_pushes_later_cues_instead_of_overflowing():
    plans = plan_placement([cue(1, 0, 1000), cue(2, 1200, 3000)], {1: 2000, 2: 500},
                           options=SyncOptions(max_speed=1.0, overflow_policy="shift",
                                               max_shift_ms=1500))
    assert plans[0].overflow_ms == 0
    assert plans[0].placed_end_ms == 2000
    assert plans[1].placed_start_ms == 2040


def test_word_timings_are_scaled_with_the_compression():
    words = {1: [WordTiming("a", 0, 500), WordTiming("b", 500, 500)]}
    plans = plan_placement([cue(1, 0, 1000), cue(2, 1400, 2000)], {1: 2000, 2: 500}, words)
    p = plans[0]
    assert p.words[0].start_ms == 0
    assert p.words[1].start_ms == 340
    assert p.words[1].duration_ms == 340
    assert p.words[-1].start_ms < p.placed_end_ms


def test_retimed_cues_match_placed_speech_and_skip_empty():
    plans = plan_placement([cue(1, 0, 1000, "a"), cue(2, 2000, 2500, ""), cue(3, 3000, 4000, "c")],
                           {1: 800, 2: 0, 3: 500})
    out = retimed_cues(plans)
    assert [c.index for c in out] == [1, 3]
    assert out[0].start_ms == 0 and out[0].end_ms == 800


def test_overlap_detection_finds_speech_collisions():
    plans = plan_placement([cue(1, 0, 1000), cue(2, 100, 2000)], {1: 900, 2: 500},
                           options=SyncOptions(min_gap_ms=0))
    problems = find_overlaps(plans)
    assert problems
