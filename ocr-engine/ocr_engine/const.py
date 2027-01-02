"""The constants every document is generated from.

Nothing here is copied into a document by hand: change a value and the manifest
and the capability answer change with it, which is what the conformance gate's
"generated from code" check proves.
"""

ID = "ocr"
NAME = "ocr"
VERSION = "1.0.0"
KIND = "reader"
OPERATIONS = ("read",)

CONTRACT_VERSION = "1.5"
MAX_FILE_MB = 8000
MAX_IMAGE_PIXELS = 100_000_000
MAX_PDF_PAGES = 2000

# Policy the user feels: how often a video is sampled, and how many frames one
# job may read. The rules are stated here because the manifest publishes them.
FRAMES_PER_SECOND = 2.0
FRAMES_PER_SECOND_RULE = (
    "two frames a second is the rate burned-in text changes at: more repeats work "
    "on frames that cannot differ, fewer misses a cue shorter than the interval. A "
    "rate above it is refused with bad_option rather than attempted: a source asked "
    "for more frames than it holds answers with fewer, which arrived as a "
    "missing-frames diagnosis instead of a refusal")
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
# Purposes are codes, not prose: free text is allowed only in the fields the
# contract names, and a purpose a consumer can key on has to be a value. What each
# code means is in docs/ENGINE-NOTES.md, section 7.
FRAME_REGIONS = (
    ("subtitle_band", "burned_in_subtitles_bottom_quarter"),
    ("full", "any_text_in_frame"),
)
# The product decision: on-screen text, titles, signs and burned-in subtitles, so
# the default reads the whole frame. The band stays as an explicit choice.
DEFAULT_FRAME_REGION = "full"
# a code rather than the paragraph it used to be: the paragraph is in
# docs/ENGINE-NOTES.md section 7 with the rest of the reasoning
FRAME_REGION_DEFAULT_RULE = "product_reads_on_screen_text_not_only_subtitles"
MAX_VIDEO_SECONDS_RULE = (
    "half an hour, which is the frame budget at the stated rate; a longer file is "
    "refused with video_too_long rather than read in part")
ENVELOPE_DAYS = 90
# The day the policy numbers below were last reviewed, which is the day their
# expiry counts from. It is a constant, not today: a policy envelope expiring
# 90 days after whenever it is generated never expires, and the shipped
# manifest then equals the generated one only on the day it was built, so the
# suite went red the next morning with no code change. Bump this date, and
# regenerate manifest.json, when the policy numbers are reviewed or the
# version changes, whichever comes first (the manifest's expiry_rule).
POLICY_ANCHOR_DATE = "2026-12-26"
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
    {"package": "numpy", "module": "numpy", "why": "image_analysis"},
    {"package": "Pillow", "module": "PIL", "why": "image_decoding"},
    {"package": "pypdfium2", "module": "pypdfium2", "why": "pdf_rendering"},
]

PROVIDERS = [
    {"id": "tesseract", "type": "local_binary", "version": "5.5.3",
     "licence": "Apache-2.0", "models": "tessdata_best"},
    {"id": "ffmpeg", "type": "external_binary", "version": "build-dependent",
     "licence": "LGPL-2.1+", "planned": False,
     "note": "required for video input and external to the installer; a GPL build "
             "must never be bundled"},
    {"id": "pdfium", "type": "bundled_library", "version": "unpinned",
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
# The measured version. 5.x is ACCEPTED, not measured here: the only tesseract 5
# run on record was an external review's, in its own sandbox, against fe0bd62a - a
# superseded build - and this package has no artefact from it. Saying "measured" of
# a run somebody else made on other bytes is how a review became a measurement in
# three shipped documents at once.
# Measured on the build chocolatey installs today. The previous measurement was
# against 4.1.1 and is not reproducible: no 4.1.1 binary is published by chocolatey
# (whose tesseract package carries no 4.x at all) or by the Mannheim archive (whose
# newest 4.1 installer is 4.1.0.20190314). Shipping numbers for a binary nobody can
# install measures the wrong thing and presents it as the measured one.
TESSERACT_TESTED = ("5.5.3",)
TESSERACT_ACCEPTED_UNMEASURED = ("5.3.4",)
TESSERACT_SUPPORTED_MAJORS = (4, 5)
TESSERACT_SUPPORTED_RULE = (
    "tesseract 5.5.3 was measured on this package, on a Windows runner with the build "
    "chocolatey installs today. The measurement this replaces was taken against 4.1.1, "
    "and it is not reproducible: that binary is published neither by chocolatey, whose "
    "tesseract package carries no 4.x at all, nor by the Mannheim archive, whose newest "
    "4.1 installer is 4.1.0.20190314. A 3.x or a 6.x binary is refused by name rather "
    "than trusted")
OPTIONAL_MODEL_SOURCE = ("the tessdata_best release of the same tesseract version, "
                         "downloaded by the app into the tessdata directory it "
                         "already resolves")
OPTIONAL_MODEL_URL = "https://github.com/tesseract-ocr/tessdata_best"
TESSERACT_REFUSAL_NOTE = (
    "A version outside that range is refused with tesseract_version_unsupported, "
    "naming the version found and the range declared, and every run reports the "
    "binary, the tessdata and the version it used in routing.chosen")

# proven is per language, not a blanket True, and it means one thing only:
# quality and cost evidence for that language ships in this package. hi/id/ms
# have synthetic burned-style CER measured outside the package (2026-12-31),
# but no quality or cost record ships here, so they are declared unproven
# with offered_for empty, exactly like ur, whose Nastaliq CER failed every
# measurement. A language with offered_for empty is refused by the read path,
# not merely hidden by a caller: declaring it is how the pinned download and
# the reason it is not offered stay visible without making it readable.
# Every optional download is pinned to one tessdata_best commit with size,
# sha256, licence and explicit consent (fr/tr/hi/id/ms/ur measured wave 1,
# de/ko/ja/es/zh-Hans from ocr-rest-pins measured 2026-12-31).
LANGUAGES = [
    {"tag": "ar", "name": "Arabic", "model": "ara+eng", "shipped": True,
     "proven": True, "offered_for": ["image", "pdf", "video"],
     "limits": [{"code": "numerals_unreliable",
                 "record": "quality.numerals.ar"}]},
    {"tag": "en", "shipped": True, "name": "English", "model": "eng",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": []},
    {"tag": "fr", "shipped": False, "name": "French", "model": "fra",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/fra.traineddata",
      "file": "fra.traineddata", "size_bytes": 3972885,
      "sha256": "907743d98915c91a3906dfbf6e48b97598346698fe53aaa797e1a064ffcac913",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "de", "shipped": False, "name": "German", "model": "deu",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/deu.traineddata",
      "file": "deu.traineddata", "size_bytes": 8628461,
      "sha256": "8407331d6aa0229dc927685c01a7938fc5a641d1a9524f74838cdac599f0d06e",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "tr", "shipped": False, "name": "Turkish", "model": "tur",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/tur.traineddata",
      "file": "tur.traineddata", "size_bytes": 7456265,
      "sha256": "e0c3338dc17503dc7d335a507c9ae01b2b46cfd07561171e1e1ac55d85e8e438",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "ko", "shipped": False, "name": "Korean", "model": "kor+eng",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/kor.traineddata",
      "file": "kor.traineddata", "size_bytes": 12528128,
      "sha256": "f888d4038348a0c3d25151e7f452bda0d74ca275b18cab146798bcbb94084fff",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "ja", "shipped": False, "name": "Japanese", "model": "jpn+eng",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/jpn.traineddata",
      "file": "jpn.traineddata", "size_bytes": 14330109,
      "sha256": "36bdf9ac823f5911e624c30d0553e890b8abc7c31a65b3ef14da943658c40b79",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "es", "shipped": False, "name": "Spanish", "model": "spa",
     "proven": True, "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/spa.traineddata",
      "file": "spa.traineddata", "size_bytes": 13570187,
      "sha256": "e2c1ffdad8b30f26c45d4017a9183d3a7f9aa69e59918be4f88b126fac99ab2c",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "zh-Hans", "name": "Chinese (Simplified)", "model": "chi_sim",
     "shipped": False, "proven": True,
     "offered_for": ["image", "pdf", "video"], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/chi_sim.traineddata",
      "file": "chi_sim.traineddata", "size_bytes": 13077423,
      "sha256": "4fef2d1306c8e87616d4d3e4c6c67faf5d44be3342290cf8f2f0f6e3aa7e735b",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "hi", "shipped": False, "name": "Hindi", "model": "hin",
     "proven": False, "offered_for": [], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/hin.traineddata",
      "file": "hin.traineddata", "size_bytes": 11895564,
      "sha256": "bd2e65a2184af08a167b0be2439e91fa5edbc4394399ca2f692b843ae26e78d6",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "id", "shipped": False, "name": "Indonesian", "model": "ind",
     "proven": False, "offered_for": [], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/ind.traineddata",
      "file": "ind.traineddata", "size_bytes": 8253606,
      "sha256": "1f6596041ffb4cd5094e5f98764db43cfde04edb8f02b988f90ebc1353ac73b8",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "ms", "shipped": False, "name": "Malay", "model": "msa",
     "proven": False, "offered_for": [], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/msa.traineddata",
      "file": "msa.traineddata", "size_bytes": 8230552,
      "sha256": "2fa693701d2fb3685cf3e0a64bc1bfb97d66a50f93c07b2ebc0ff360ea62621f",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
    {"tag": "ur", "shipped": False, "name": "Urdu", "model": "urd",
     "proven": False, "offered_for": [], "limits": [],
     "obtain": {"mechanism": "optional_download",
      "url": "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/62367fe704461011109aafb29855b0ebb74b6f3d/urd.traineddata",
      "file": "urd.traineddata", "size_bytes": 7994323,
      "sha256": "65af3f6e50a3c3df15d7b405aab5d467e53433207745c8f5be5b8ff1a58a67c8",
      "license": "Apache-2.0", "consent_required": True,
      "note": "pinned tessdata_best commit 62367fe704461011109aafb29855b0ebb74b6f3d; verify sha256 before use"}},
]

STATE_KEY = "ocr"
SETTINGS_KEY = "ocr.settings"
