"""Time PDF reads through the package, the same way the image bench times images.

Writes reports/bench_pdf.json: one row per run, so the cost record behind the
manifest names an artefact that exists.
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def gate_pdf(directory: str) -> str:
    """The one-page PDF the conformance gate writes: Helvetica 12 pt, one line."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        None,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    stream = b"BT /F1 12 Tf 20 50 Td (The gate speaks once. And then it listens.) Tj ET"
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
    path = str(Path(directory) / "input.pdf")
    Path(path).write_bytes(bytes(out))
    return path


def main(runs: int = 5) -> int:
    from ocr_engine import OcrEngine

    work = Path(tempfile.mkdtemp(prefix="bench-pdf-"))
    pdf = gate_pdf(str(work))
    engine = OcrEngine(state_path=str(work / "state" / "state.json"))
    rows = []
    for index in range(runs):
        started = time.monotonic()
        result = engine.run({"job_id": f"bench-{index}", "operation": "read",
                             "inputs": [{"path": pdf}],
                             "outputs_dir": str(work / f"out-{index}")},
                            progress=lambda event: None, cancel=lambda: False)
        elapsed = round((time.monotonic() - started) * 1000, 1)
        rows.append({"run": index, "ms": elapsed, "status": result["status"],
                     "pages": 1, "bytes": Path(pdf).stat().st_size})
    values = [row["ms"] for row in rows if row["status"] == "ok"]
    document = {"artefact": "one-page PDF, Helvetica 12 pt, one line of text",
                "pdf": "the gate's own fixture, reproduced by this script",
                "dpi": 200, "language": "auto", "rows": rows, "values": values,
                "n": len(values)}
    document.update(stamp())
    target = ROOT / "reports" / "bench_pdf.json"
    target.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"values": values, "n": len(values),
                      "median": sorted(values)[len(values) // 2] if values else None}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
