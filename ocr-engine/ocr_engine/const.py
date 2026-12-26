"""The constants every document is generated from.

Nothing here is copied into a document by hand: change a value and the manifest
and the capability answer change with it, which is what the conformance gate's
"generated from code" check proves.
"""

ID = "ocr"
NAME = "OCR"
VERSION = "1.0.0"
KIND = "reader"
OPERATIONS = ("read",)

CONTRACT_VERSION = "1.3"
MAX_FILE_MB = 8000
MAX_IMAGE_PIXELS = 100_000_000
MAX_PDF_PAGES = 2000

# Policy the user feels: how often a video is sampled, and how many frames one
# job may read. The rules are stated here because the manifest publishes them.
FRAMES_PER_SECOND = 2.0
FRAMES_PER_SECOND_RULE = (
    "two frames a second is the rate burned-in text changes at: more repeats work "
    "on frames that cannot differ, fewer misses a cue shorter than the interval")
MAX_FRAMES = 3600
# how many frames are written to disk at once while a video is read
FRAME_WINDOW = 40
MAX_FRAMES_RULE = (
    "the frame budget one job may read; past it the job is refused with "
    "video_too_long instead of running for hours")
MAX_VIDEO_SECONDS = 1800
SUBTITLE_BAND = 0.25
SUBTITLE_BAND_RULE = (
    "the bottom quarter of the frame is where burned-in subtitles sit; the band is "
    "a choice, not a correction, and text above it is missed")
MAX_PARALLEL = 2
MAX_PARALLEL_RULE = (
    "two workers is the most this engine runs: each is a tesseract process with its "
    "own memory, and more of them buy nothing a two-core machine can use")
DEFAULT_PARALLEL = 1
FRAME_REGIONS = (
    ("subtitle_band", "reads only the bottom quarter, where burned-in subtitles "
                      "sit: the three cues of a test clip come back exactly, and "
                      "text outside that band is missed"),
    ("full", "reads any text anywhere in the frame, and costs what a whole frame "
             "costs: on a busy background it also reads noise as text, which is "
             "what a wrong cue looks like"),
)
# The product decision: on-screen text, titles, signs and burned-in subtitles, so
# the default reads the whole frame. The band stays as an explicit choice.
DEFAULT_FRAME_REGION = "full"
FRAME_REGION_DEFAULT_RULE = (
    "the default is the full frame because the product reads on-screen text, "
    "titles, signs and burned-in subtitles, and a band default misses every title "
    "and sign in the video; the band is offered as an explicit choice for a clip "
    "that carries only subtitles, and it is faster and quieter there")
MAX_VIDEO_SECONDS_RULE = (
    "half an hour, which is the frame budget at the stated rate; a longer file is "
    "refused with video_too_long rather than read in part")
ENVELOPE_DAYS = 90
MIN_SAMPLES = 3

LICENCE = {
    "id": "proprietary",
    "path": "ocr_engine/LICENSE",
    "copyright": "Copyright (c) 2026 Aasem Emam. All rights reserved.",
    "dependencies_file": "ocr_engine/THIRD_PARTY_NOTICES.md",
}

# Every Python package this engine imports and does not bundle. An app that
# installs the engine has to install these first; requirements.txt ships beside it.
PYTHON_DEPENDENCIES = [
    {"package": "numpy", "module": "numpy", "why": "image analysis: ink, contrast, "
                                                    "skew, text height"},
    {"package": "Pillow", "module": "PIL", "why": "decoding and preparing images"},
    {"package": "pypdfium2", "module": "pypdfium2", "why": "rendering PDF pages"},
]

PROVIDERS = [
    {"id": "tesseract", "type": "local_binary", "version": "4.1.1",
     "licence": "Apache-2.0", "models": "tessdata_best"},
    {"id": "ffmpeg", "type": "external_binary", "version": "build-dependent",
     "licence": "LGPL-2.1+", "planned": False,
     "note": "required for video input and external to the installer; a GPL build "
             "must never be bundled"},
    {"id": "pdfium", "type": "bundled_library", "version": "to be pinned at build",
     "licence": "BSD-3-Clause",
     "note": "PDF pages; recorded in THIRD_PARTY_NOTICES.md"},
]

# The product needs Arabic and English, so those two models ship inside the
# package and are the only ones a fresh machine can read. Everything else is
# declared as an optional download with a named mechanism: declaring nine
# languages and shipping none of their models made the availability story untrue.
SHIPPED_MODELS = ("ara", "eng")
# Every quality number in this package was measured against these files. A swap to
# a smaller or faster variant is a re-measurement, not a rename.
MODEL_VARIANT = "tessdata_best"
# The shipped files carry "4.00.00alpha" in their own header, and that is the
# tesseract major they are read by. A binary from another major reads nothing and
# used to say ok while doing it.
MODEL_TESSERACT_MAJOR = 4
# A declared external version the machine cannot meet is an undeclared dependency
# with a different name: the app reads the manifest and believes something false.
# So the manifest states a range, the range is what has been measured, and the
# engine reports the version it found and refuses what is outside it.
TESSERACT_TESTED = ("4.1.1", "5.3.4")
TESSERACT_SUPPORTED_MAJORS = (4, 5)
TESSERACT_SUPPORTED_RULE = (
    "tesseract 4 and 5 both read the shipped models: 4.1.1 and 5.3.4 were measured "
    "on this package. A 3.x or a 6.x binary has not been measured and is refused by "
    "name rather than trusted")
OPTIONAL_MODEL_SOURCE = ("the tessdata_best release of the same tesseract version, "
                         "downloaded by the app into the tessdata directory it "
                         "already resolves")

LANGUAGES = [
    {"tag": "ar", "name": "Arabic", "model": "ara+eng", "shipped": True,
     "offered_for": ["image", "pdf", "video"],
     "limits": [{"code": "numerals_unreliable",
                 "record": "quality.numerals.ar"}]},
    {"tag": "en", "shipped": True, "name": "English", "model": "eng",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "fr", "shipped": False, "name": "French", "model": "fra",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "de", "shipped": False, "name": "German", "model": "deu",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "tr", "shipped": False, "name": "Turkish", "model": "tur",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "ko", "shipped": False, "name": "Korean", "model": "kor+eng",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "ja", "shipped": False, "name": "Japanese", "model": "jpn+eng",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "es", "shipped": False, "name": "Spanish", "model": "spa",
     "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "zh-Hans", "name": "Chinese (Simplified)", "model": "chi_sim", "shipped": False,
     "offered_for": ["image", "pdf", "video"], "limits": []},
]

STATE_KEY = "ocr"
SETTINGS_KEY = "ocr.settings"
