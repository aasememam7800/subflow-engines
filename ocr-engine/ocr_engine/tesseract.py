"""Thin, tested wrapper around the tesseract command line.

Two outputs are requested in a single run: TSV for word boxes and confidence,
and TXT for the recogniser's own line order (which is already correct for RTL
scripts). Nothing here re-implements bidi."""
from __future__ import annotations

import csv
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .errors import Cancelled
from .text import clean_output
from .workdir import work_directory


class TesseractError(RuntimeError):
    """A failure about the binary or its models.

    `code` is set where the machine fact is actually known - the binary ran and
    failed, or no binary was found - so the contract's code is decided at the raise
    site instead of guessed afterwards from the message text. Exceptions that carry
    no code keep the old text mapping, which is what the remaining raise sites use.
    """

    code: str | None = None

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        if code:
            self.code = code


def find_binary(explicit: str | None = None) -> str:
    """The binary to run: what the caller passed, then the env var, then the copy
    the app ships beside the package, then the system install.

    The shipped copy wins over the system one on purpose: a machine with an old
    system tesseract and no Arabic model must not read Arabic with the wrong
    thing."""
    shipped = Path(__file__).resolve().parent.parent
    # a normal Windows install is tesseract.exe on PATH or under Program Files, and
    # "tesseract" without the extension never resolves there
    names = ("tesseract", "tesseract.exe")
    candidates = [explicit, os.environ.get("OCR_TESSERACT")]
    for name in names:
        for folder in ("", "bin", "vendor"):
            candidates.append(str(shipped / folder / name))
    for name in names:
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
        if root:
            candidates.append(os.path.join(root, "Tesseract-OCR", "tesseract.exe"))
    # an explicit path that is not a file is a caller error, not a reason to fall
    # back to some other tesseract and read with the wrong thing silently
    for explicit_path in (explicit, os.environ.get("OCR_TESSERACT")):
        if explicit_path and not Path(explicit_path).is_file():
            raise TesseractError(
                f"the tesseract path given ({explicit_path}) is not a file")
    for candidate in candidates:
        # a folder named tesseract beside the package used to be executed
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise TesseractError(
        "tesseract not found: it is not beside the package, not on PATH, and "
        "OCR_TESSERACT names nothing. Install it or set OCR_TESSERACT.",
        code="tesseract_missing")


def find_tessdata(explicit: str | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("OCR_TESSDATA"):
        candidates.append(Path(os.environ["OCR_TESSDATA"]))
    candidates.append(Path(__file__).resolve().parent.parent / "tessdata")
    # models sit beside the binary on a Windows install
    try:
        beside = Path(find_binary()).resolve().parent / "tessdata"
        candidates.append(beside)
    except TesseractError:
        pass
    candidates.extend(sorted(Path("/usr/share/tesseract-ocr").glob("*/tessdata")))
    candidates.append(Path("/usr/share/tessdata"))
    for path in candidates:
        if path.is_dir() and any(path.glob("*.traineddata")):
            return path
    raise TesseractError(
        "no tessdata directory with traineddata files found; set OCR_TESSDATA."
    )


def _ascii_path(path: Path) -> bool:
    try:
        str(path).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _short_path(path: Path) -> Path | None:
    """The 8.3 form of a Windows path, when the volume has short names enabled.

    Tesseract reads TESSDATA_PREFIX with the process's ANSI codepage, so a path with
    Arabic characters arrives at the binary with question marks in it, the directory
    it names does not exist, and the language never loads. The short form is ASCII
    and reaches the same directory. It is not always available: 8dot3name can be
    disabled by policy, which is why this returns None rather than assuming."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        get_short = ctypes.windll.kernel32.GetShortPathNameW
        get_short.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        get_short.restype = wintypes.DWORD
        needed = get_short(str(path), None, 0)
        if not needed:
            return None
        buffer = ctypes.create_unicode_buffer(needed)
        if not get_short(str(path), buffer, needed):
            return None
        short = Path(buffer.value)
        return short if _ascii_path(short) else None
    except Exception:
        return None


def _tree_hash(directory: Path) -> str:
    """One hash over every file the recogniser will read: the models and the output
    configs. A staged copy that is not hashed can go stale without saying so."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*")
                       if p.is_file() and p.name != ".complete"):
        try:
            body = path.read_bytes()
        except OSError as exc:
            # a model nobody can read is a named failure, not an internal error: the
            # app has to tell "download the model" from "the recogniser broke"
            raise TesseractError(
                f"the model file {path} could not be read ({exc.strerror or exc}): "
                f"this engine hashes every file it will use, and it cannot vouch for "
                f"a file it cannot read") from None
        digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(body)
    return digest.hexdigest()


def stage_tessdata(source: Path, state_dir: Path) -> Path:
    """Copy the models and configs to an ASCII path under the state directory.

    Used only when the real path cannot be represented to the binary and the short
    form is unavailable. Keyed by the hash of what it copies, so a package update
    stages a new directory and an unchanged one is reused instead of copied again.
    configs/ travels with the models: staging that dropped it would bring back the
    defect where tesseract wrote nothing and the job said ok."""
    key = _tree_hash(source)[:16]
    target = state_dir / f"tessdata-{key}"
    if (target / ".complete").exists():
        return target
    target.mkdir(parents=True, exist_ok=True)
    try:
        for item in source.iterdir():
            if item.is_dir():
                shutil.copytree(item, target / item.name, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target / item.name)
    except OSError as exc:
        raise TesseractError(
            f"the tessdata at {source} could not be copied to {target} "
            f"({exc.strerror or exc}): the read would use a partial model set, so it "
            f"is refused instead") from None
    if _tree_hash(target) != _tree_hash(source):
        raise TesseractError(
            f"the staged tessdata at {target} does not match {source}: the copy was "
            f"not faithful, so the read would use a different model than the one "
            f"the package ships")
    (target / ".complete").write_text(key, encoding="utf-8")
    return target


def resolve_tessdata(path: Path, state_dir: Path | None = None) -> dict:
    """The tessdata to use, how it got there, and what is in it.

    The method is recorded rather than assumed: an app reading the result can see
    whether the models came from the package, from a short path, or from a staged
    copy, and the hash says which models they were."""
    path = Path(path).resolve()
    method = "given"
    used = path
    if not _ascii_path(path):
        short = _short_path(path)
        if short is not None:
            used, method = short, "short_path"
        elif state_dir is not None and os.name == "nt":
            used, method = stage_tessdata(path, Path(state_dir)), "staged"
    return {"path": str(used),
            "method": method,
            "source": str(path),
            "files_sha256": _tree_hash(used),
            "languages": sorted(p.stem for p in used.glob("*.traineddata")),
            "has_configs": (used / "configs" / "tsv").exists()}


class Tesseract:
    def __init__(self, binary: str | None = None, tessdata: str | Path | None = None,
                 timeout: int = 180, temp_dir: str | None = None):
        self.binary = find_binary(binary)
        self.temp_dir = temp_dir
        found = find_tessdata(str(tessdata) if tessdata else None)
        # the path the binary is actually given, and how it got that way: a Windows
        # profile with an Arabic name cannot be handed to tesseract as it stands
        self.tessdata_record = resolve_tessdata(found, temp_dir)
        self.tessdata = Path(self.tessdata_record["path"])
        self.timeout = timeout
        self._version: str | None = None
        self._langs: set[str] | None = None

    # -- environment -------------------------------------------------------
    @property
    def version(self) -> str:
        if self._version is None:
            out = subprocess.run([self.binary, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            self._version = (out.stdout or out.stderr).splitlines()[0].strip()
        return self._version

    @property
    def major_version(self) -> int:
        """The major number of the binary in front of us, parsed from --version."""
        first = self.version
        for token in first.replace("tesseract", " ").split():
            if token[:1].isdigit():
                return int(token.split(".")[0])
        return 0

    def check_output_configs(self) -> None:
        """Tesseract writes TSV and TXT through config files it finds in
        <tessdata>/configs. Without them it writes nothing and says so only on
        stderr, which the engine used to swallow: the read came back empty and ok."""
        missing = [name for name in ("tsv", "txt")
                   if not (Path(self.tessdata) / "configs" / name).is_file()]
        if missing:
            raise TesseractError(
                f"the tessdata at {self.tessdata} has no configs/ entry for "
                f"{', '.join(missing)}: tesseract writes nothing without them, so "
                f"this read is refused instead of returning an empty page")

    def check_model_major(self) -> None:
        """Report the version found, and refuse one outside the declared range.

        The manifest declares a supported range, so a machine outside it has to be
        a named refusal rather than a silent wrong answer: an app that reads
        "tesseract 4.1.1" and gets a 5.x binary has been told something untrue."""
        from .const import TESSERACT_SUPPORTED_MAJORS
        major = self.major_version
        if major and major not in TESSERACT_SUPPORTED_MAJORS:
            # the version found, in full: a user with 3.05.02 needs to see 3.05.02,
            # because that is the thing they can act on, and a bare "3.x" leaves
            # them guessing which binary on their machine answered
            raise TesseractError(
                f"tesseract {self.version!r} at {self.binary} is outside the "
                f"supported range {TESSERACT_SUPPORTED_MAJORS}.x: this package was "
                f"measured on tesseract 4.1.1, accepts 5.x unmeasured, and will not "
                f"claim a version it has not been measured on")

    def require_lang(self, model: str) -> None:
        """Every model the read asked for is present, or this is a named failure.

        Loading eng because ara failed turns "I could not read Arabic" into "I read
        something", which is worse than a refusal: the app cannot tell the two
        apart and neither can the user."""
        if not model or model in ("auto",):
            return
        available = self.available_langs()
        missing = [part for part in str(model).split("+") if part and part not in available]
        if missing:
            raise TesseractError(
                f"the language model(s) {', '.join(missing)} did not load from "
                f"{self.tessdata}: the read asked for {model!r} and that model is not "
                f"there. Installed: {', '.join(sorted(available)) or 'none'}")
        # the file being in the directory is not the same as the binary loading it
        resolvable = self.list_langs()
        unloadable = [part for part in str(model).split("+")
                      if part and part not in resolvable]
        if unloadable:
            raise TesseractError(
                f"tesseract did not load the language model(s) "
                f"{', '.join(unloadable)} from the tessdata it was given at "
                f"{self.tessdata}, although the file is there: the read asked for "
                f"{model!r}. tesseract lists {', '.join(sorted(resolvable)) or 'nothing'}")

    def list_langs(self) -> set[str]:
        """The languages tesseract itself resolves at the prefix we hand it.

        The directory holding a model file is not evidence that the binary can load
        it: a TESSDATA_PREFIX mangled by the ANSI codepage leaves the file in place
        and the language unloadable, which is exactly the Windows defect. This asks
        the binary."""
        out = subprocess.run([self.binary, "--list-langs"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace",
                             env=self._env(), timeout=60)
        if out.returncode != 0:
            # the binary is present and it ran: it failed, which is not the same
            # machine fact as "no tesseract was found". Reported as missing, this
            # told a user with a half-copied install to install what they had.
            raise TesseractError(
                f"tesseract could not list its languages at {self.tessdata} "
                f"({out.returncode}): {(out.stderr or out.stdout).strip()[:400]}",
                code="tesseract_failed")
        langs = set()
        for line in (out.stdout or "").splitlines():
            line = line.strip()
            if line and " " not in line and not line.endswith(":"):
                langs.add(line)
        return langs

    def available_langs(self) -> set[str]:
        if self._langs is None:
            self._langs = {p.stem for p in self.tessdata.glob("*.traineddata")}
        return set(self._langs)

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["TESSDATA_PREFIX"] = str(self.tessdata)
        env.setdefault("OMP_THREAD_LIMIT", "1")
        return env

    # -- recognition -------------------------------------------------------
    def ocr(
        self,
        image: Image.Image | str | Path,
        *,
        lang: str = "eng",
        psm: int = 3,
        oem: int = 1,
        extra: tuple[str, ...] = (),
        timeout: int | None = None,
        cancel=None,
    ) -> dict:
        """Recognise one image. Returns text, mean confidence, word rows and stderr."""
        missing = [l for l in lang.split("+") if l not in self.available_langs()]
        if missing:
            raise TesseractError(
                f"language(s) {missing} not installed in {self.tessdata}; "
                f"available: {sorted(self.available_langs())}"
            )
        if self.temp_dir:
            try:
                # the state directory can vanish between two jobs; a work
                # directory that cannot be made is a named failure
                os.makedirs(self.temp_dir, exist_ok=True)
            except OSError as exc:
                raise TesseractError(
                    f"the work directory {self.temp_dir} cannot be created: {exc}") from None
        with work_directory(prefix="ocr-tess-", dir=self.temp_dir) as tmp:
            tmpdir = Path(tmp)
            if isinstance(image, Image.Image):
                image_path = tmpdir / "input.png"
                image.save(image_path)
            else:
                given = Path(image)
                if not given.exists():
                    raise TesseractError(f"image not found: {given}")
                # the binary is given a bare name with cwd set to the work
                # directory, so a path from outside it was not found at all:
                # "cannot read input file". Bringing the file in keeps the argv
                # relative, which is why the name is relative in the first place
                # (a temp path under an Arabic Windows user name must not reach it)
                if given.resolve().parent != Path(tmpdir).resolve():
                    image_path = Path(tmpdir) / ("input" + given.suffix)
                    shutil.copyfile(given, image_path)
                else:
                    image_path = given
            outbase = tmpdir / "out"
            # relative names with cwd set to the work directory: a temp path under
            # an Arabic Windows user name must never reach tesseract's argv
            cmd = [self.binary, image_path.name, outbase.name,
                   "-l", lang, "--psm", str(psm), "--oem", str(oem), *extra,
                   "tsv", "txt"]
            try:
                if cancel is None:
                    proc = subprocess.run(cmd, cwd=str(tmpdir), capture_output=True,
                                          text=True, encoding="utf-8",
                                          errors="replace", env=self._env(),
                                          timeout=timeout or self.timeout)
                else:
                    # a cancel has to reach the process: a 180 s tesseract pass is
                    # the longest wait this engine can impose on a person
                    proc = self._run_cancellable(cmd, str(tmpdir),
                                                 timeout or self.timeout, cancel)
            except OSError as exc:
                raise TesseractError(
                    f"tesseract could not be run at {self.binary}: {exc}") from None
            except subprocess.TimeoutExpired:
                # a hung recogniser is a failure of this engine to answer, not an
                # exception the app has to catch: name it and let the job fail
                raise TesseractError(
                    f"tesseract did not answer within {timeout or self.timeout} s on "
                    f"{image_path.name}; the page was abandoned") from None
            if proc.returncode != 0:
                raise TesseractError(f"tesseract failed ({proc.returncode}): {proc.stderr.strip()[:500]}")
            # the signal the broken build produced and nothing read: tesseract says
            # which language it could not load, exits 0, and writes an empty page
            complaint = (proc.stderr or "")
            for marker in ("Failed loading language", "Error opening data file",
                           "couldn't load any languages", "TESSDATA_PREFIX"):
                if marker.lower() in complaint.lower():
                    raise TesseractError(
                        f"tesseract reported that it did not load the model for "
                        f"{lang!r} from {self.tessdata}: "
                        f"{complaint.strip().splitlines()[0][:300]}")
            tsv_path = outbase.with_suffix(".tsv")
            txt_path = outbase.with_suffix(".txt")
            rows = self._parse_tsv(tsv_path) if tsv_path.exists() else []
            text = clean_output(txt_path.read_text(encoding="utf-8", errors="replace")) if txt_path.exists() else ""
            stderr = "\n".join(
                line for line in proc.stderr.splitlines()
                if "Invalid resolution" not in line and line.strip()
            )
            return {"text": text, "rows": rows, "stderr": stderr,
                    "conf": self.mean_conf(rows), "lang": lang, "psm": psm}

    def _run_cancellable(self, cmd, cwd: str, timeout: float, cancel):
        """Run and stop: the process is killed when the caller cancels.

        The wait is a poll rather than communicate(timeout=...): the only way to see
        a cancel while one recogniser pass is running is to look for it, and one
        dense page can hold the process for most of a minute."""
        import time as _time
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", env=self._env())
        started = _time.monotonic()
        while proc.poll() is None:
            if callable(cancel) and cancel():
                proc.kill()
                proc.communicate()
                # a stopped process is not a broken one: this has to reach the app
                # as cancelled, and it used to be a TesseractError that no caller
                # could tell apart from a failed read
                raise Cancelled("the read was cancelled while tesseract was working "
                                "on one page; the process was stopped "
                                f"{_time.monotonic() - started:.1f} s into the pass")
            if _time.monotonic() - started > timeout:
                proc.kill()
                proc.communicate()
                raise TesseractError(
                    f"tesseract did not answer within {timeout} s; it was stopped")
            _time.sleep(0.2)
        out, err = proc.communicate()
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

    @staticmethod
    def _parse_tsv(path: Path) -> list[dict]:
        rows: list[dict] = []
        with path.open(newline="", encoding="utf-8", errors="replace") as handle:
            reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
            for raw in reader:
                try:
                    if int(raw.get("level", 0)) != 5:
                        continue
                    conf = float(raw.get("conf", -1))
                    text = (raw.get("text") or "").strip()
                    if conf < 0 or not text:
                        continue
                    rows.append({
                        "block": int(raw.get("block_num", 0)),
                        "par": int(raw.get("par_num", 0)),
                        "line": int(raw.get("line_num", 0)),
                        "conf": conf,
                        "text": text,
                        "left": int(raw.get("left", 0)),
                        "top": int(raw.get("top", 0)),
                        "width": int(raw.get("width", 0)),
                        "height": int(raw.get("height", 0)),
                    })
                except (TypeError, ValueError):
                    continue
        return rows

    @staticmethod
    def mean_conf(rows: list[dict]) -> float:
        weight = sum(max(1, len(r["text"])) for r in rows)
        if not weight:
            return 0.0
        return sum(r["conf"] * max(1, len(r["text"])) for r in rows) / weight
