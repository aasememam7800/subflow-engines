"""Write manifest.json from the code. R5: the shipped file must equal the generated one."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def build(target: str | Path | None = None) -> Path:
    # The tests digest is rebuilt here, in the pack step, before the manifest
    # that publishes it: a signed cut once shipped a digest naming 25 test
    # files while carrying 26, because nothing in the pack path rebuilt it.
    sys.path.insert(0, str(ROOT / "tools"))
    import build_tests_digest
    build_tests_digest.main()
    from ocr_engine import create_engine
    work = tempfile.mkdtemp(prefix="manifest-")
    engine = create_engine(state_path=str(Path(work) / "state" / "state.json"))
    path = Path(target) if target else ROOT / "manifest.json"
    path.write_text(json.dumps(engine.manifest(), indent=1, ensure_ascii=False) + "\n", newline="\n",
                    encoding="utf-8")
    return path


if __name__ == "__main__":
    print(build())
