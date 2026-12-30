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


def test_recorded_first_second_lines_stay_two_cues():
    # DESIGN.md section 10, the recorded case: in the 10-second test video
    # "The first subtitle line." (0.5-3.5 s) and "The second subtitle
    # line." (4.0-7.0 s) were reported as one cue from 0.5 s to 7.0 s.
    # Readings at 2 fps, one empty frame between the lines.
    frames = ([(0.5 + 0.5 * i, "The first subtitle line.", 90)
               for i in range(6)]
              + [(3.5, "", 0)]
              + [(4.0 + 0.5 * i, "The second subtitle line.", 90)
                 for i in range(6)])
    cues = frames_to_cues(frames, min_conf=50)
    assert [c.text for c in cues] == ["The first subtitle line.",
                                      "The second subtitle line."], \
        [c.to_dict() for c in cues]
    assert cues[0].start == 0.5 and cues[0].end == 3.5
    assert cues[1].start == 4.0 and cues[1].end == 7.0


def test_one_word_change_in_a_long_line_starts_a_new_cue():
    # The discriminating form of the recorded case. Whole-line similarity
    # of these two lines is above the 0.90 default - only "first"/"second"
    # differs in an eleven-word line - so similarity, the digit guard and
    # the negation guard all pass and the old rule merged them into one
    # cue. The word rule must split them.
    first = "The first subtitle line is shown on the screen tonight."
    second = "The second subtitle line is shown on the screen tonight."
    frames = ([(0.5 + 0.5 * i, first, 90) for i in range(6)]
              + [(3.5, "", 0)]
              + [(4.0 + 0.5 * i, second, 90) for i in range(6)])
    cues = frames_to_cues(frames, min_conf=50)
    assert [c.text for c in cues] == [first, second], \
        [c.to_dict() for c in cues]
    assert cues[0].end == 3.5 and cues[1].start == 4.0


def test_arabic_one_word_change_splits_but_folding_noise_merges():
    first = "هذا هو السطر الأول من الترجمة الظاهرة على الشاشة الآن"
    second = "هذا هو السطر الثاني من الترجمة الظاهرة على الشاشة الآن"
    frames = [(0.5 + 0.5 * i, first, 90) for i in range(4)] + \
             [(2.5 + 0.5 * i, second, 90) for i in range(4)]
    cues = frames_to_cues(frames, min_conf=50)
    assert [c.text for c in cues] == [first, second], \
        [c.to_dict() for c in cues]
    # the same line re-read with a diacritic and a teh-marbuta variant is
    # one cue: folding absorbs both before the word comparison
    noisy = [(0.0, "مرحبا بكم في الترجمة", 90),
             (0.5, "مرحباً بكم في الترجمه", 91),
             (1.0, "مرحبا بكم في الترجمة", 92)]
    cues = frames_to_cues(noisy, min_conf=50)
    assert len(cues) == 1, [c.to_dict() for c in cues]


def test_added_word_splits_and_spacing_only_merges():
    frames = [(0.0, "we leave at dawn", 90), (0.5, "we leave at dawn", 90),
              (1.0, "we leave at dawn now", 90),
              (1.5, "we leave at dawn now", 90)]
    cues = frames_to_cues(frames, min_conf=50)
    assert [c.text for c in cues] == ["we leave at dawn",
                                      "we leave at dawn now"]
    frames = [(0.0, "the sub title line", 90),
              (0.5, "the subtitle line", 91),
              (1.0, "the subtitle line", 92)]
    cues = frames_to_cues(frames, min_conf=50)
    assert len(cues) == 1, [c.to_dict() for c in cues]
