from ocr_engine.layout import frames_to_cues, lines_from_rows, order_lines
from ocr_engine.types import BBox, Line, Word


def _row(text, line, left, top=10, conf=90, width=60, height=20, block=1, par=1):
    return {"block": block, "par": par, "line": line, "text": text, "conf": conf,
            "left": left, "top": top, "width": width, "height": height}


def test_lines_from_rows_groups_by_line_id():
    rows = [_row("hello", 1, 10), _row("world", 1, 80), _row("second", 2, 10, top=60)]
    lines = lines_from_rows(rows)
    assert [ln.text for ln in lines] == ["hello world", "second"]
    assert lines[0].conf == 90
    assert lines[0].bbox.left == 10 and lines[0].bbox.right == 140


def test_lines_from_rows_keeps_recogniser_word_order():
    # tesseract emits RTL words in logical order; the engine must not reverse them
    rows = [_row("مرحبا", 1, 600), _row("بكم", 1, 400), _row("في", 1, 300)]
    line = lines_from_rows(rows)[0]
    assert line.text == "مرحبا بكم في"
    assert line.direction == "rtl"


def test_lines_from_rows_weights_confidence_by_length():
    rows = [_row("a", 1, 0, conf=100), _row("longerword", 1, 20, conf=0)]
    line = lines_from_rows(rows)[0]
    assert line.conf < 20


def test_order_lines_sorts_rows_top_to_bottom():
    lines = [Line("bottom", 90, BBox(10, 100, 100, 20)), Line("top", 90, BBox(10, 10, 100, 20))]
    assert [ln.text for ln in order_lines(lines)] == ["top", "bottom"]


def test_order_lines_uses_right_to_left_for_rtl_rows():
    right = Line("أول", 90, BBox(400, 10, 100, 20), direction="rtl")
    left = Line("ثاني", 90, BBox(100, 12, 100, 20), direction="rtl")
    assert [ln.text for ln in order_lines([left, right])] == ["أول", "ثاني"]


def test_order_lines_uses_left_to_right_for_ltr_rows():
    left = Line("first", 90, BBox(100, 10, 100, 20), direction="ltr")
    right = Line("second", 90, BBox(400, 12, 100, 20), direction="ltr")
    assert [ln.text for ln in order_lines([right, left])] == ["first", "second"]


def test_frames_to_cues_groups_identical_neighbours():
    frames = [(0.0, "hello there", 90), (0.5, "hello there", 91), (1.0, "hello there", 92),
              (1.5, "second line", 88), (2.0, "second line", 89)]
    cues = frames_to_cues(frames, min_conf=50)
    assert [c.text for c in cues] == ["hello there", "second line"]
    assert cues[0].start == 0.0 and cues[0].end == 1.5
    assert cues[1].start == 1.5


def test_frames_to_cues_keeps_highest_confidence_text():
    frames = [(0.0, "helo there", 60), (0.5, "hello there", 95)]
    cues = frames_to_cues(frames, min_conf=50)
    assert cues[0].text == "hello there"
    assert cues[0].conf > 70


def test_cues_drop_low_confidence():
    frames = [(0.0, "garbage text", 10), (0.5, "garbage text", 12)]
    assert frames_to_cues(frames, min_conf=50) == []


def test_cues_drop_short_and_tiny_readings():
    frames = [(0.0, "x", 90), (0.5, "y", 90)]
    assert frames_to_cues(frames, min_conf=50, min_chars=2) == []


def test_frames_to_cues_handles_gaps_without_merging_across_them():
    # the same line appears, disappears for two seconds, then appears again
    frames = [(0.0, "same text", 90), (0.5, "same text", 90), (1.0, "same text", 90),
              (3.5, "same text", 90), (4.0, "same text", 90)]
    cues = frames_to_cues(frames, min_conf=50)
    assert len(cues) == 2, [c.to_dict() for c in cues]
    assert cues[0].end <= 1.6 and cues[1].start >= 3.4
