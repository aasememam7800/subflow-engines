"""One state store for every engine, one key per engine id.

The app owns the path. An engine reads and writes only its own key, so three
engines cannot fight over a config file or a cache.

Two things this file owes the app:

* A corrupt state file is never silently treated as an empty one. It is moved
  aside under a timestamped name, the engine starts clean, and the move is
  reported, so the app can see that something was lost instead of watching a
  measured number quietly disappear.
* A read-modify-write runs under a lock that other processes honour, so two
  runs at once cannot lose one another's update.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

try:                        # POSIX
    import fcntl
except ImportError:         # Windows
    fcntl = None
    import msvcrt

SCHEMA = 1

# How long to wait for another process to finish its write before giving up.
LOCK_TIMEOUT_S = 10.0
LOCK_POLL_S = 0.05
# A read that fails is retried this many times, this far apart, before it counts
# as unreadable. A Windows sharing violation clears in milliseconds.
READ_ATTEMPTS = 4
READ_RETRY_S = 0.1
# Windows refusals that mean "the file is open right now", not "you may not write
# here": ERROR_SHARING_VIOLATION (32) and ERROR_LOCK_VIOLATION (33) from a reader or
# a scanner holding the file, and ERROR_ACCESS_DENIED (5), which is what a replace
# against a handle opened without FILE_SHARE_DELETE returns. A real ACL denial also
# arrives as 5, so 5 is retried and then reported with the attempts named rather than
# treated as permanent on sight: a delay before the same error is cheaper than losing
# an update to a reader that blinked.
REPLACE_TRANSIENT_WINERRORS = frozenset({5, 32, 33})


# The neutral variable an app or a person should use.
STATE_VAR = "ENGINE_STATE_DIR"
# Accepted only because this build environment sets it. Nothing a user would set,
# and nothing a shipped app should rely on.
BUILD_ENV_VAR = "INSTINCT_ENGINE_STATE"

NO_PATH = ("no state path supplied: set ENGINE_STATE_DIR (or pass a state path; the CLI "
           "takes --state-dir). The engine does not choose a location on the user's "
           "machine.")


def default_path() -> str:
    """The supplied path, or nothing. An engine never invents a home directory.

    Order: the explicit argument (see StateStore), then ENGINE_STATE_DIR, then
    INSTINCT_ENGINE_STATE, which exists only for this build environment.
    """
    return os.environ.get(STATE_VAR) or os.environ.get(BUILD_ENV_VAR) or ""


def _stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%dT%H%M%S")


class StateStore:
    def __init__(self, path: str = None, engine_id: str = "tts"):
        if path:
            # a directory is accepted: the engine writes its own file inside it
            self.path = os.path.join(path, "engine-state.json") if os.path.isdir(path) else path
            self.source = "the state path argument"
        elif os.environ.get(STATE_VAR):
            self.path = os.environ[STATE_VAR]
            if os.path.isdir(self.path):
                self.path = os.path.join(self.path, "engine-state.json")
            self.source = STATE_VAR
        elif os.environ.get(BUILD_ENV_VAR):
            self.path = os.environ[BUILD_ENV_VAR]
            if os.path.isdir(self.path):
                self.path = os.path.join(self.path, "engine-state.json")
            self.source = BUILD_ENV_VAR
        else:
            self.path, self.source = "", ""
        self.engine_id = engine_id
        # Files moved aside this process because they parsed as garbage.
        self.quarantined: List[str] = []
        # Set when the file exists but could not be read at all. That is a
        # different thing from corruption: nothing is moved, and nothing is
        # written over it, because the contents may be perfectly good.
        self.unreadable: str = ""

    # -- quarantine -------------------------------------------------------
    def _quarantine(self, why: str) -> str:
        """Move the unreadable file aside and return where it went.

        The name keeps the original beside a timestamp, so nothing is deleted
        and a person can still recover whatever was in it.
        """
        if not self.path or not os.path.exists(self.path):
            return ""
        target = f"{self.path}.corrupt-{_stamp()}"
        counter = 1
        while os.path.exists(target):
            counter += 1
            target = f"{self.path}.corrupt-{_stamp()}-{counter}"
        try:
            os.replace(self.path, target)
        except OSError:
            return ""
        self.quarantined.append(target)
        return target

    def _read(self) -> Dict[str, Any]:
        if not self.path:
            return {"schema": SCHEMA, "engines": {}}
        if not os.path.exists(self.path):
            return {"schema": SCHEMA, "engines": {}}
        raw = None
        for attempt in range(READ_ATTEMPTS):
            try:
                with open(self.path, "r", encoding="utf-8") as fh:
                    raw = fh.read()
                break
            except OSError as exc:
                # A sharing violation from a backup or antivirus agent lasts a
                # few hundred milliseconds. Retry before calling it unreadable,
                # and never move a file the engine could not read: it may be
                # perfectly good, and it is not ours to discard.
                self.unreadable = f"{type(exc).__name__}: {exc}"
                if attempt + 1 < READ_ATTEMPTS:
                    time.sleep(READ_RETRY_S)
        if raw is None:
            return {"schema": SCHEMA, "engines": {}}
        self.unreadable = ""
        try:
            data = json.loads(raw)
        except ValueError as exc:
            self._quarantine(f"not JSON: {exc}")
            return {"schema": SCHEMA, "engines": {}}
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            self._quarantine("not a schema 1 engine state file")
            return {"schema": SCHEMA, "engines": {}}
        data.setdefault("engines", {})
        return data

    def take_quarantine_note(self) -> str:
        """The one-line warning about the state file, or '' when nothing happened."""
        if self.unreadable:
            note = (f"state_unreadable: {self.path} could not be read "
                    f"({self.unreadable}); nothing was moved and this run records no "
                    f"measurements, so the file keeps whatever it holds")
            self.unreadable = ""
            return note
        if not self.quarantined:
            return ""
        moved = ", ".join(self.quarantined)
        note = (f"state_quarantined: the state file was not valid JSON or not schema "
                f"{SCHEMA}, so it was moved aside to {moved}; the engine started from empty "
                f"state, and earlier measurements are not carried in this run")
        self.quarantined = []
        return note

    def problem(self) -> str:
        """Why this path cannot be used, or an empty string when it can."""
        if not self.path:
            return NO_PATH
        # The path is rendered, not repr()d. A repr doubles every backslash, so on
        # Windows the message read C:\\Users\\runneradmin\\... while the caller had
        # handed in C:\Users\runneradmin\..., and a reader comparing the two saw a
        # difference that was only in the quoting.
        where = f"{self.source}={self.path}" if self.source and self.source.isupper() \
            else f"{self.source} {self.path}"
        if os.path.isdir(self.path):
            return f"{where} is a directory, not a state file"
        directory = os.path.dirname(os.path.abspath(self.path)) or "."
        try:
            os.makedirs(directory, exist_ok=True)
            probe = tempfile.NamedTemporaryFile(dir=directory, prefix=".probe-", delete=True)
            probe.close()
        except OSError as exc:
            return f"{where} cannot be written: {exc.strerror or exc}"
        # A file that exists but cannot be written is not a refusal: the run can
        # still deliver, and the write path reports its own failure as a warning
        # instead of taking the delivery down with it.
        return ""

    # -- cross-process lock ----------------------------------------------
    @contextmanager
    def _locked(self, timeout_s: float = None):
        """Hold an exclusive lock on the state file's sibling lock file.

        Another process holding the lock for longer than timeout_s is a named
        failure, not a silent lost update: two runs must not both believe they
        wrote the store.
        """
        timeout_s = LOCK_TIMEOUT_S if timeout_s is None else timeout_s
        if not self.path:
            yield
            return
        lock_path = self.path + ".lock"
        directory = os.path.dirname(os.path.abspath(lock_path)) or "."
        os.makedirs(directory, exist_ok=True)
        fh = open(lock_path, "a+b")
        deadline = time.monotonic() + timeout_s
        try:
            while True:
                try:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    else:                       # Windows
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(
                            f"state_lock_timeout: {lock_path} is held by another process "
                            f"after {timeout_s:.0f} s; this run did not write the state "
                            f"store")
                    time.sleep(LOCK_POLL_S)
            try:
                yield
            finally:
                try:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    else:
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        finally:
            fh.close()

    # -- reads and writes -------------------------------------------------
    def get(self) -> Dict[str, Any]:
        return dict(self._read()["engines"].get(self.engine_id) or {})

    def update(self, values: Dict[str, Any]) -> Dict[str, Any]:
        why = self.problem()
        if why:
            raise RuntimeError(why)
        with self._locked():
            # Read inside the lock: a value another process wrote between our
            # read and our write must not be overwritten by a stale copy.
            data = self._read()
            if self.unreadable:
                raise RuntimeError(
                    f"state_unreadable: {self.path} could not be read "
                    f"({self.unreadable}); writing would replace a file whose contents "
                    f"could not be seen")
            current = dict(data["engines"].get(self.engine_id) or {})
            current.update(values)
            data["engines"][self.engine_id] = current
            directory = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=directory, prefix=".state-", suffix=".json")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False, indent=2)
                    fh.write("\n")
                # A reader polling this file holds it open for a moment, and Windows
                # refuses to replace a file that is open: the same transient failure
                # the read path already retries for. Retried here for the same reason,
                # then raised with the same name if it never clears.
                #
                # Three codes mean that, not two. The retry used to cover 32 and 33
                # only, and a Windows runner lost five updates to a thread that died on
                # ERROR_ACCESS_DENIED (5) instead - a replace against a handle opened
                # without FILE_SHARE_DELETE returns 5, not 32, so the code that meant
                # "a reader blinked" was reported as "you may not write here". The two
                # are still told apart in the message: what was retried, and how often,
                # is named in the error a caller sees.
                last = None
                for attempt in range(READ_ATTEMPTS):
                    try:
                        os.replace(tmp, self.path)
                        last = None
                        break
                    except PermissionError as exc:
                        if getattr(exc, "winerror", None) not in REPLACE_TRANSIENT_WINERRORS:
                            raise PermissionError(
                                f"state_unwritable: {self.path} could not be written "
                                f"({exc}); the store was not changed and nothing was "
                                f"quarantined") from exc
                        last = exc
                        if attempt + 1 < READ_ATTEMPTS:
                            time.sleep(READ_RETRY_S)
                if last is not None:
                    raise PermissionError(
                        f"state_unwritable: {self.path} could not be written "
                        f"({last}) after {READ_ATTEMPTS} attempts, winerror "
                        f"{getattr(last, 'winerror', None)}; the store was not changed "
                        f"and nothing was quarantined") from last
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        return current
