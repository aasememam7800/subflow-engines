"""The contract names what the package exports, and what it dots into is importable.

Two questions, and a green here answers exactly those two: does the contract mention every
exported name inside a section that says what it promises, and does every type the contract
dots into exist. It does not answer whether the sentences are true - nothing mechanical can -
and the note at the bottom says so, because a reader who takes a green gate as proof of
honesty has been misled by us rather than by the contract.

The shape this gate exists to refuse: a list of sixteen names with no promises beside them
satisfies "every name appears" and promises nothing, which is the defect tonight produced
five times in prose. So the check reads the section headings, not only the words.
"""

from __future__ import annotations

import os
import re

import engine_link

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(ROOT, "CONTRACT.md")
PROMISE_HEADING = "the types the app holds"
EXEMPT_HEADING = "not part of the contract"
EXAMPLE_MARK = "<!-- example -->"


def _sections(text=None):
    """The document as (heading, body) pairs, fenced code removed, preamble included.

    The preamble - everything before the first `## ` - is kept under the heading "", and
    it is kept on purpose: it is the block a reader starts with, and a type named there
    is as visible as one in a section. The names test drops it, which is strict in the
    right direction; the dot test must not, which is the hole this comment closes.
    """

    text = open(CONTRACT, encoding="utf-8").read() if text is None else text
    parts = re.split(r"(?m)^## ", text)
    out = []
    for index, part in enumerate(parts):
        if index == 0:
            # The whole preamble is body: partitioning it would make its first line a
            # heading and drop it, which is the same hole one line narrower.
            heading, body = "", part
        else:
            heading, _, body = part.partition("\n")
        kept, fenced = [], False
        for line in body.splitlines():
            if line.strip().startswith("```"):
                fenced = not fenced
                continue
            if not fenced:
                kept.append(line)
        out.append((("" if index == 0 else heading.strip()), "\n".join(kept)))
    return out


def _ghost_dots(text):
    """Dotted capitalised names the package does not export, with where they were found.

    A dot inside a fenced block is an example, and so is a line marked with EXAMPLE_MARK.
    Everything else is the contract telling a reader about a type, and a type a reader
    cannot import is a promise the layer cannot keep.
    """

    ghosts = []
    for heading, body in _sections(text):
        for line in body.splitlines():
            if EXAMPLE_MARK in line:
                continue
            for root in re.findall(r"\b([A-Z][A-Za-z0-9_]*)\.[A-Za-z_]", line):
                if not hasattr(engine_link, root):
                    ghosts.append((root, heading or "the preamble"))
    return ghosts


def _mentions(text, name):
    return re.search(r"`%s`|\b%s\b" % (re.escape(name), re.escape(name)), text)


def test_the_contract_promises_every_type_the_package_exports():
    """Mentioned is not enough: it has to be in a section that says what it promises.

    A bare inventory list satisfies "every name appears" and promises nothing, so the
    failure message says which of the two a missing name failed, and names the section a
    promise has to be in.
    """

    # The preamble is dropped here on purpose: a name mentioned only in the five lines at
    # the top counts as unmentioned, which is strict in the safe direction. The dot test
    # keeps it, because a ghost type named there is as visible to a reader as any other.
    sections = [(heading, body) for heading, body in _sections() if heading]
    promising = [body for heading, body in sections if PROMISE_HEADING in heading.lower()]
    exempt = [body for heading, body in sections if EXEMPT_HEADING in heading.lower()]
    assert promising, ("no section headed %r in CONTRACT.md, so no exported name can be "
                       "promised there" % PROMISE_HEADING)

    unmentioned, unpromised = [], []
    for name in engine_link.__all__:
        if not any(_mentions(body, name) for _h, body in sections):
            unmentioned.append(name)
        elif not any(_mentions(body, name) for body in promising + exempt):
            unpromised.append(name)

    assert not unmentioned, (
        "exported and not mentioned anywhere in CONTRACT.md: %s. A name the app can import "
        "and the contract never mentions is a name the app reads without a promise."
        % ", ".join(unmentioned))
    assert not unpromised, (
        "exported, mentioned, and not in a section that says what it promises: %s. Being "
        "named is not being promised - put it in %r with what the app gets, or in a section "
        "headed %r with the reason the app may still read it. Do not fix this by adding the "
        "name to a list." % (", ".join(unpromised), PROMISE_HEADING, EXEMPT_HEADING))


def test_every_type_the_contract_dots_into_is_importable():
    """A dotted name in the contract is a type the reader is told exists.

    The dot has to be inside a fenced example or on a line marked `<!-- example -->`,
    which is how a sentence about an engine's own class stays a sentence instead of
    becoming an allow-list entry nobody reviews.
    """

    ghosts = _ghost_dots(open(CONTRACT, encoding="utf-8").read())
    marked = sum(1 for _h, body in _sections()
                 for line in body.splitlines() if EXAMPLE_MARK in line)
    assert marked, "no line in CONTRACT.md is marked %r" % EXAMPLE_MARK
    assert not ghosts, (
        "CONTRACT.md dots into names the package does not export: %s. Either export the "
        "type or mark the line %r, so the contract never tells a reader about a type it "
        "cannot import." % (", ".join(sorted({"%s (%s)" % g for g in ghosts})), EXAMPLE_MARK))


def test_a_ghost_in_the_preamble_is_reported():
    """The five lines before the first heading are scanned too.

    They were not, and a ghost type there passed both tests: the split on `^## ` kept
    parts[1:] and the preamble went with parts[0]. That is a check reporting green on a
    contract that names a type nobody can import, which is the one thing this file exists
    to prevent, so the preamble is driven here with a name the package does not export.
    """

    document = ("Intro: see `PreambleGhost.thing` for the detail.\n\n"
                "## A section\n\nNothing dotted here.\n")
    ghosts = _ghost_dots(document)
    assert ("PreambleGhost", "the preamble") in ghosts, ghosts

    # And a fenced block or a marked line in the preamble is still an example, not a ghost.
    fenced = "```\nPreambleGhost.thing\n```\n\n## A section\n"
    assert not _ghost_dots(fenced), _ghost_dots(fenced)
    marked = "See `PreambleGhost.thing`.  %s\n\n## A section\n" % EXAMPLE_MARK
    assert not _ghost_dots(marked), _ghost_dots(marked)


# What this gate does not prove, written here because a green is easy to over-read:
# it proves the contract mentions what the package exports and that what it dots into
# exists. It cannot prove the sentence beside a name is true, and it cannot see a false
# claim in prose that mentions no type at all - which is the other half of tonight's
# failures. It catches drift, which is what a suite can do.
