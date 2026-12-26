"""Where an engine keeps what it knows, and nowhere else.

A location is never invented: without one the engine refuses with a named error
and creates nothing. Given a directory it writes only inside it.
"""
from __future__ import annotations

import datetime
import json
import os

from .const import SETTINGS_KEY, STATE_KEY
from .errors import MissingStateError, StateUnwritableError


class StateStore:
    def __init__(self, state_path: str | None = None, store: str | None = None):
        if not state_path:
            raise MissingStateError(
                "no state location was given: the app must pass state_path, and this "
                "engine does not read a default from the user's home")
        # a directory handed in is the store's home; a file path means its directory
        # the argument names a directory. A path that does not exist yet used to be
        # treated as a file, so the store wrote into its parent.
        candidate = os.path.abspath(state_path)
        if os.path.exists(candidate) and not os.path.isdir(candidate):
            self.dir = os.path.dirname(candidate)
        else:
            self.dir = candidate
        self.root = os.path.join(self.dir, STATE_KEY)
        self.jobs_path = os.path.join(self.root, "jobs.jsonl")
        self.costs_path = os.path.join(self.root, "costs.json")
        self.settings_path = os.path.join(self.root, SETTINGS_KEY + ".json")
        # set when the store had to rebuild itself after the directory vanished:
        # costs, settings and job history are gone, and the app has to be told
        self.recreated = False
        self._seed()

    # -- files -----------------------------------------------------------
    def files(self) -> dict:
        return {"jobs": self.jobs_path, "costs": self.costs_path,
                "settings": self.settings_path}

    def settings_files(self) -> dict:
        return {"settings": self.settings_path}

    def _seed(self) -> None:
        os.makedirs(self.root, exist_ok=True)
        if not os.path.exists(self.jobs_path):
            open(self.jobs_path, "a", encoding="utf-8").close()
        if not os.path.exists(self.costs_path):
            self._write(self.costs_path, {"samples": {}, "updated_at": _now()})
        if not os.path.exists(self.settings_path):
            self._write(self.settings_path, {"language": None, "options": {},
                                             "updated_at": _now()})

    @staticmethod
    def _write(path: str, doc: dict) -> None:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=1)

    # -- records ---------------------------------------------------------
    def record_job(self, entry: dict) -> None:
        line = json.dumps({"recorded_at": _now(), **entry}, ensure_ascii=False)
        try:
            # the directory can be deleted between two jobs; a store that cannot
            # write is a named failure, never a bare OSError out of the engine
            if not os.path.isdir(self.root):
                self.recreated = True
            os.makedirs(self.root, exist_ok=True)
            with open(self.jobs_path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError as exc:
            raise StateUnwritableError(
                f"the state directory {self.root} cannot be written: {exc}") from None

    def read_costs(self) -> dict:
        try:
            with open(self.costs_path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return {"samples": {}}

    def write_costs(self, doc: dict) -> None:
        self._write(self.costs_path, {**doc, "updated_at": _now()})

    def read_settings(self) -> dict:
        try:
            with open(self.settings_path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return {}


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
