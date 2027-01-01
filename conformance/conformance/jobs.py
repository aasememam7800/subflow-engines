"""A runnable job for an engine, derived from its own manifest.

The gate must exercise one real run. It reads the manifest for the operation and
the input kinds it declares, then supplies the first kind it can actually build
from what is written here: text, subtitles, audio, an image, or a one-page PDF.
An engine that declares a kind the harness cannot supply gets a finding naming
that kind, never a silent skip and never a reason to overstate what it reads.

Contract v1.3 declares one shape for a job's inputs: a list of {kind, path}.
The mapping shape this harness used to build for subtitle jobs is kept only as a
named fault injection (`--input-shape mapping`), so the self-test can prove the
gate would see a harness that regressed to it.
"""
from __future__ import annotations

import math
import os
import struct
import wave
import zlib

SUBTITLE = """1
00:00:00,000 --> 00:00:01,200
The gate speaks once.

2
00:00:01,400 --> 00:00:02,600
And then it listens.
"""
SENTENCE = "The gate speaks once. And then it listens."

KIND_FORMATS = {
    "text": ("txt",),
    "subtitles": ("srt", "vtt"),
    "subtitle": ("srt", "vtt"),
    "audio": ("wav", "mp3"),
    "media": ("wav", "mp3"),
    "video": ("mp4", "mkv"),
    "image": ("png", "jpg", "jpeg"),
    "pdf": ("pdf",),
    "document": ("pdf",),
}


def write_text(directory: str) -> str:
    path = os.path.join(directory, "input.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(SENTENCE + "\n")
    return path


def write_srt(directory: str) -> str:
    path = os.path.join(directory, "input.srt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(SUBTITLE)
    return path


def write_wav(directory: str) -> str:
    path = os.path.join(directory, "input.wav")
    rate, seconds = 8000, 0.6
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(int(rate * seconds))))
    return path


def write_png(directory: str) -> str:
    """A real 4x4 PNG with known content: white field, a black diagonal."""
    path = os.path.join(directory, "input.png")
    width = height = 4

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body +
                struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    raw = b""
    for y in range(height):
        raw += b"\x00"
        for x in range(width):
            raw += b"\x00\x00\x00" if x == y else b"\xff\xff\xff"
    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        handle.write(chunk(b"IDAT", zlib.compress(raw)))
        handle.write(chunk(b"IEND", b""))
    return path


def write_pdf(directory: str) -> str:
    """A one-page PDF carrying SENTENCE, with a correct cross-reference table."""
    path = os.path.join(directory, "input.pdf")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        None,   # the content stream, filled in below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    stream = ("BT /F1 12 Tf 20 50 Td (" + SENTENCE + ") Tj ET").encode("ascii")
    objects[3] = (b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
                  + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n"
            f"{start}\n%%EOF\n").encode()
    with open(path, "wb") as handle:
        handle.write(bytes(out))
    return path


WRITERS = {"text": write_text, "subtitles": write_srt, "subtitle": write_srt,
           "media": write_wav, "audio": write_wav, "image": write_png,
           "pdf": write_pdf, "document": write_pdf}


def make_input(kind: str, directory: str):
    writer = WRITERS.get((kind or "").lower())
    if writer is None:
        return None
    return writer(directory)


def _video(directory: str):
    """A video needs an encoder; use ffmpeg when it is on PATH, else nothing."""
    import shutil
    import subprocess
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    path = os.path.join(directory, "input.mp4")
    completed = subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=white:s=32x32:d=0.4",
         "-pix_fmt", "yuv420p", path], capture_output=True)
    return path if completed.returncode == 0 and os.path.exists(path) else None


WRITERS["video"] = _video


def inputs_as_list(kind: str, path: str) -> list:
    """The declared shape: a list of {kind, path}."""
    return [{"kind": kind, "path": path}]


def inputs_as_mapping(kind: str, path: str) -> dict:
    """The 1.0 shape, kept only as a fault injection: a mapping of kind to path."""
    return {kind: path}


INPUT_SHAPES = {"list": inputs_as_list, "mapping": inputs_as_mapping}


def candidate_jobs(manifest: dict, workdir: str, capabilities: dict | None = None,
                   input_shape: str = "list") -> list:
    """One job per operation, on the first declared input kind we can supply."""
    jobs = []
    for operation in manifest.get("operations") or []:
        if not isinstance(operation, dict) or not operation.get("id"):
            continue
        kinds = operation.get("accepts") or []
        supplied = [(kind, make_input(kind, workdir)) for kind in kinds]
        supplied = [(kind, path) for kind, path in supplied if path]
        if not supplied:
            jobs.append({"operation": operation["id"], "kinds": kinds,
                         "unsupplyable": True})
            continue
        for chosen_kind, input_path in supplied:
            jobs.append(_job_for(operation, chosen_kind, input_path, manifest,
                                 capabilities, workdir, input_shape))
    jobs.sort(key=lambda job: (1 if job.get("unsupplyable") else 0,
                               0 if job.get("options") else 1))
    return jobs


def network_provider(manifest: dict):
    """The provider a job must name, when the engine declares one that is online.

    Contract 1.5: an engine that sends the job's own content to a service names
    that provider on every job and affirms consent for the run, because the app
    has to ask before anything leaves the machine. A provider entry that says
    `network: true` is such a service; an entry that carries a `type` is a local
    dependency - a binary or a bundled library - and needs neither.
    """
    for row in manifest.get("providers") or []:
        if isinstance(row, dict) and row.get("id") and row.get("network") is True:
            return str(row["id"])
    return None


def _job_for(operation, chosen_kind, input_path, manifest, capabilities, workdir,
             input_shape: str = "list"):
    shape = INPUT_SHAPES.get(input_shape) or inputs_as_list
    if True:
        produces = [row for row in (manifest.get("produces") or [])
                    if isinstance(row, dict)]
        rows = [row for row in ((capabilities or {}).get("costs") or [])
                if isinstance(row, dict) and row.get("format")]
        measured = {row["format"] for row in rows}
        measured_audio = {row["format"] for row in rows
                          if (row.get("intent") or "audio") == "audio"}
        options = {}
        for produced in produces:
            if produced.get("kind") in (operation.get("produces") or []) \
                    and produced.get("formats"):
                formats = list(produced["formats"])
                formats.sort(key=lambda f: 0 if f in measured_audio else
                             (1 if f in measured else 2))
                if produced.get("kind") == "audio":
                    options["format"] = formats[0]
                elif produced.get("kind") in ("media", "video", "image", "pdf",
                                              "document", "text"):
                    options["target_format"] = formats[0]
                break
        languages = [row.get("tag") for row in (manifest.get("languages") or [])
                     if isinstance(row, dict) and row.get("tag")]
        languages.sort(key=lambda tag: 0 if str(tag).lower().startswith("en") else 1)
        if languages and chosen_kind in ("subtitles", "subtitle", "text"):
            options["languages"] = [{"tag": languages[0]}]
        provider = network_provider(manifest)
        if provider:
            # the same two things the app sends: the provider it chose, and the
            # consent the user gave. A harness that named neither would get
            # further than the app can, which is the opposite of what a gate is for
            options["provider"] = provider
            options["online_consent"] = True
        return {
            "job_id": f"gate-{operation['id']}-{chosen_kind}",
            "engine": manifest.get("id"),
            "operation": operation["id"],
            "input_kind": chosen_kind,
            "inputs": shape(chosen_kind, input_path),
            "options": options,
            "outputs_dir": os.path.join(workdir, f"out-{operation['id']}-{chosen_kind}"),
        }


def normalise_job(job: dict, outputs_dir: str) -> dict:
    job = dict(job)
    job.setdefault("job_id", "gate-job")
    job["outputs_dir"] = outputs_dir
    return job
