"""What may ship in an archive, in one place, asked by the packer and the tests.

The packer is what decides what ships, so the rule has to live where the packer
can call it. A test that walks a filtered view is checking a tree that is not the
archive: the reviewer proved the difference by putting a script under
tts_engine/.cache/, where a walker that skips that directory cannot see it, and
watching a real pack ship it with every guard green. This module is the answer:
tools/pack.sh applies it to the member list of the archive it is about to write,
over every path including anything under a directory the tests skip.

The script rule, stated so nobody has to infer it: a shell script may ship only
from tools/. That is not a matter of taste. The build tool that refuses a bad
archive has to travel inside the archive it guards, so it has to be shipped, and
tools/ is the only place in this tree where shipping a script is true of the
thing that lives there. Any .sh anywhere under tools/, nested or not, is allowed;
nothing under tts_engine/, tests/ or the root has any business being executable.
A future tool that needs to ship a script from somewhere else is a decision
someone makes deliberately and records in AUDIT.md - not a directory added to a
list here.

The rule is about names, not contents, and that is deliberate. `LICENSE` is in the
name allowlist, which is checked before the suffix rule, so a file called LICENSE
ships from any directory whatever is inside it - the reviewer put a shebang file at
samples/LICENSE and the packer accepted it. That is the limit of a policy that
judges a file by its name and suffix: it says nothing about what a shipped file
does, only about what it is called. The sentence above about executables is
therefore true of names - nothing outside tools/ may be a shell script by name -
and reading contents to make it true of behaviour would be a different policy and a
much worse one: it would need a definition of "executable" that survives every
encoding, it would fail open on whatever it could not parse, and it would be
deciding what ships while pretending to be a name rule.
`test_a_file_named_LICENSE_ships_from_anywhere` holds that decision in place so the
next reader meets it as a decision rather than as an oversight.

This module is itself part of the archive, and it is allowed by the same rules it
enforces: it is a .py under tools/, and .py is a kind we ship wherever it lives.
The only path-specific rule in the file is the .sh one above, and this module is
not an exception to anything. There is no circularity to resolve: the policy is
asked about every member including this file, and it answers about this file the
same way it answers about any other .py.

Nothing here decides whether a file is *wanted*; only whether it is a kind we
ship. Content checks live in the tests.
"""
import os

# Removed by tools/pack.sh before it packs, and created by running the tests.
# The walkers skip them so a test can run against a working tree; the packer
# clears them, so they cannot reach an archive either way.
PACKER_CLEANS = {"__pycache__", ".pytest_cache"}

# Never shipped, and never skipped by the packer's check: a file under one of
# these is refused by name rather than made invisible. This is the difference the
# reviewer found.
NEVER_SHIPPED = {".cache", "out", ".git", ".staging"}

ALLOWED_SUFFIXES = {".py", ".md", ".txt", ".json", ".srt", ".vtt", ".cfg", ".toml"}
ALLOWED_NAMES = {"LICENSE"}
ROOT_NAME = "tts_engine"          # the directory name the archive carries


def posix(rel):
    """A path in the one spelling this package records: forward slashes.

    Every path that is compared, recorded or printed goes through here. A finding
    that differs by platform is a finding that cannot be compared across runs, and
    a baseline written on one platform must describe the same sources on another.
    """
    return rel.replace("\\", "/")


def strip_root(rel):
    rel = posix(rel)
    while rel.startswith("./"):
        rel = rel[2:]
    if rel.startswith(ROOT_NAME + "/"):
        rel = rel[len(ROOT_NAME) + 1:]
    return rel


def refusal(rel):
    """Why this path may not ship, or None if it may.

    One function answers for both callers, so a rule cannot pass in a test and
    fail in the packer, or the other way round.
    """
    rel = strip_root(rel)
    if not rel or rel.endswith("/"):
        return None
    parts = rel.split("/")
    for part in parts[:-1]:
        if part in NEVER_SHIPPED:
            return f"lives under {part}/, a directory that never ships"
    name = parts[-1]
    # Bytecode is excluded by the directory it lives in (__pycache__, above), not by
    # its suffix: a .pyc outside __pycache__ is a file this package would ship, and a
    # suffix rule would drop it from the archive while the build still counted it.
    if name.endswith((".pyc", ".pyo")) and "__pycache__" not in parts[:-1]:
        return ("a compiled file outside __pycache__, which is a file we do not ship "
                "and must not be dropped silently")
    if name in ALLOWED_NAMES:
        return None
    suffix = os.path.splitext(name)[1]
    if suffix in ALLOWED_SUFFIXES:
        return None
    if suffix == ".sh":
        if rel.startswith("tools/"):
            return None
        return "a shell script outside tools/"
    return f"a kind of file we do not ship ({suffix or 'no suffix'})"


def allowed(rel):
    return refusal(rel) is None


def check_paths(paths):
    """Every path that may not ship, with its reason, in the order given."""
    found = []
    for path in paths:
        reason = refusal(path)
        if reason:
            found.append((posix(path), reason))
    return found


def walk_paths(root):
    """Every file under root, relative to root, unfiltered except the caches.

    The point is that nothing is skipped for looking uninteresting: a directory
    that never ships is walked and its files are refused, not hidden.
    """
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in PACKER_CLEANS)
        for name in sorted(files):
            out.append(posix(os.path.relpath(os.path.join(base, name), root)))
    return out


def python_sources(root):
    """Every .py this package ships, relative to root, in one spelling."""
    out = []
    for sub in ("tts_engine", "tests", "tools"):
        for base, dirs, files in os.walk(os.path.join(root, sub)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in sorted(files):
                if name.endswith(".py"):
                    out.append(posix(os.path.relpath(os.path.join(base, name), root)))
    return sorted(out)


def baseline_problems(root, baseline, sha, sources=None):
    """Every disagreement between the shipped sources and the baseline record.

    The comparison runs on one spelling, so a tree walked on Windows and a record
    written on Linux describe the same sources. It lives here rather than inside the
    packer so a test can ask the packer's question without running the packer.
    """
    sources = python_sources(root) if sources is None else [posix(x) for x in sources]
    problems = []
    for rel in sources:
        want = baseline.get(rel)
        if want is None:
            problems.append(f"{rel}: shipped but not in the baseline")
        elif sha(os.path.join(root, rel)) != want:
            problems.append(f"{rel}: does not match the baseline")
    for rel in sorted(baseline):
        if rel not in sources:
            problems.append(f"{rel}: in the baseline but not shipped")
    return problems
