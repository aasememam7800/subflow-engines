"""The installation that produced a number, in a form a reader can recompute.

A cost row is a measurement of a machine: a tesseract binary and the model files it loaded.
"Measured on this machine" is only meaningful if the reader can compute the same identity on
its own machine and compare, so this is a content digest of the binary and of every model the
engine actually resolves - not a hostname and not a machine id, which a reader cannot
recompute and which would make every row read as foreign forever.

Two things it deliberately does NOT do, both learned by reading it against contract 1.4
section 6:

  It does not digest the binary's PATH. The same bytes at a different path gave a different
  identity, so "the same installation as mine" meant "the same installation at the same
  path", and a reader who installed the same tesseract elsewhere read every row as foreign.
  The path is recorded beside the digest, where a reader can see it without it changing the
  answer.

  It does not invent an identity when it cannot read what it is identifying. A digest of an
  unreadable file is "", and an identity computed over "" identifies nothing while looking
  like an answer - which is worse than a null, because a null is honest. When the binary
  cannot be read the identity is None and a token says why, and section 6.2's rule follows:
  nothing is published as current.
"""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from . import const

# the tokens that go in build_identity_reason. Codes, not prose: the app matches them.
REASON_BINARY_UNREADABLE = "binary_unreadable"
REASON_BINARY_MISSING = "binary_missing"
REASON_MODELS_UNREADABLE = "models_unreadable"


def _sha256(path: str | os.PathLike) -> str:
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256()
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
            return digest.hexdigest()
    except OSError:
        return ""


def _readable(path: str | os.PathLike) -> bool:
    """Whether this process can read the file's bytes, which is what a digest needs.

    Separate from existence on purpose: on Windows an ACL can allow execute and deny read,
    and a binary the engine can run but cannot hash is exactly the case section 6.2 is
    about."""
    try:
        with open(path, "rb") as handle:
            handle.read(1)
        return True
    except OSError:
        return False


def identity_of(binary_sha256: str, version: str, models: dict) -> str:
    """The digest over what identifies an installation, and nothing about where it lives.

    The binary's bytes, the version it reports, and the digest of every model the engine
    resolves. A reader with the same three computes the same string whatever directory each
    of them sits in."""
    body = {
        "tesseract": {"binary_sha256": binary_sha256, "version": version},
        "models": dict(models),
    }
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _find_binary() -> str:
    from .tesseract import find_binary
    return str(find_binary())


def _tesseract_version(binary: str) -> str:
    from .tesseract import Tesseract
    return str(Tesseract(binary=binary).version or "")


def _model_digests() -> dict:
    from .tesseract import find_tessdata
    model_dir = Path(find_tessdata())
    # the SHIPPED models, not every model on disk: a reader with the package has these and
    # can recompute the digest, and an optional download the app makes later does not
    # silently change what the identity means
    return {name: _sha256(model_dir / f"{name}.traineddata")
            for name in const.SHIPPED_MODELS
            if (model_dir / f"{name}.traineddata").is_file()}


@lru_cache(maxsize=1)
def installation() -> dict:
    """The binary, the models, and the digest over both - or None and a reason.

    Best effort about WHAT it can see, and strict about what it will claim: a part that
    cannot be read is not silently digested as "", because an identity over nothing is a
    claim with nothing behind it."""
    binary, version, models = "", "", {}
    reason = None
    try:
        binary = _find_binary()
    except Exception:
        binary = ""
    if not binary:
        reason = REASON_BINARY_MISSING
    elif not _readable(binary):
        # the file exists and this process cannot read it: no digest, no identity
        reason = REASON_BINARY_UNREADABLE
    else:
        try:
            version = _tesseract_version(binary)
        except Exception:
            version = ""
        try:
            models = _model_digests()
        except Exception:
            models = {}
        if not models or any(not digest for digest in models.values()):
            # a model the engine resolves but cannot read is the same defect one file over
            reason = REASON_MODELS_UNREADABLE
    binary_sha = _sha256(binary) if binary and reason is None else ""
    if reason is None and not binary_sha:
        # the read succeeded a byte at a time and the digest still came back empty: the file
        # is not readable as bytes, whatever _readable saw. An empty digest is not an
        # identity, and this is the branch that decides it.
        reason = REASON_BINARY_UNREADABLE
    digest = identity_of(binary_sha, version, models) if reason is None else None
    return {
        # the BASENAME, not the absolute path: contract 1.4 section 5 says a record shipped
        # inside a package names no absolute path, and this one shipped /usr/bin/tesseract -
        # the same defect family as a tree path, in a document the app reads. The bytes are
        # identified by the digest; the name says which command was run.
        "tesseract": {"binary": os.path.basename(binary) if binary else "",
                      "binary_sha256": binary_sha, "version": version},
        "models": models,
        "identity": digest,
        "build_identity_reason": reason,
    }


def identity() -> str:
    """Just the digest, for stamping a row. Empty when it cannot be named."""
    return installation()["identity"] or ""


def build_block() -> dict:
    """What goes into a measurement table's `build` field.

    A dict, not a string: the gate reads `build` as a mapping and looks for an identity
    inside it, and a string has no inside. The pointer a gate rewrites is /build/identity.
    The binary's path sits here, beside the identity rather than inside it - a reader can
    see where the binary was without that changing what the identity says."""
    # a copy: installation() is cached, and a caller that adds to the cached dict would be
    # editing every later reader's identity block
    block = dict(installation())
    block["models"] = dict(block.get("models") or {})
    block["tesseract"] = dict(block.get("tesseract") or {})
    block["engine_build"] = const.VERSION
    block["note"] = ("the installation that measured these rows: the digest of the tesseract "
                     "binary and of every model file the engine resolves, taken together. A "
                     "reader can recompute it on its own machine and compare; the binary's "
                     "path is recorded beside the identity and is not part of it, so the same "
                     "installation at a different path is the same identity. A table whose "
                     "identity is not this installation's is not published as a cost")
    return block


# Identities this engine published before r56, and what each one named. The old rule put the
# binary's PATH inside the digested body; the same installation therefore had a different
# name on every machine, and on this machine it was the one below. The parts are identical -
# same binary digest, same version, same model digests - so a row stamped with the old name
# is a row this installation measured, and moving the stamp is a rename rather than a new
# measurement. Proved rather than asserted: recomputing the old body (path inside) from the
# current parts reproduces c77cf168... exactly, and the two bodies differ in one key.
PREVIOUS_IDENTITIES = {
    "c77cf168d9ad39ff9f96629fe1d43e33aebeb4c8c457cb7d9a914a6279d10d53":
        "the same installation under the rule that digested the binary's path; the path is "
        "now recorded beside the identity instead of inside it",
}


def migrate(stamp: str) -> str:
    """A stamp from a previous naming rule, translated to this installation's name.

    Only a stamp that names a previous identity is translated, and only when this
    installation has an identity to translate it to: a stamp from another machine stays
    exactly as it is, so it keeps reading as foreign."""
    current = identity()
    if not stamp or not current:
        return stamp
    if stamp == current:
        return stamp
    return current if stamp in PREVIOUS_IDENTITIES else stamp
