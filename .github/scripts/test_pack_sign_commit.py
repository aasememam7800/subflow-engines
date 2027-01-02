"""The pack sign script's README note, driven on the shapes that went stale.

Earlier pack runs inserted their paragraph after the authority sentence
without removing the one they superseded, so packages/README.md carried
"tts r85 did not move" under a paragraph saying tts r85 was re-cut. The
note then lived in one marked block that each pack replaced, but its text
was a constant naming that cut, so the next pack would have written
r85/r77 again. The note is now derived from EXPECTED.json and the engine
manifests, and these tests drive it with the next cut's numbers.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pack_sign_commit as pack

LEGACY = """\
These three rows are the files in this directory - the bytes the jobs extract - and they
are copied from EXPECTED.json, which is the authority.
tts r85 and ocr r77 were re-cut under the same numbers after review refused the first signed bytes: ur was readable despite being declared unoffered, hi/id/ms were proven with no evidence in the package, pt-BR was missing from voices.by_language and accepts, and the OCR tests digest named 25 of 26 files. ur, hi, id and ms stay declared unproven, not offered, and refused by the read path.

ocr r77 was re-cut under the same number after CI refused the first signed bytes (a bare size_bytes in the manifest and the language_cost_not_measured record undeclared in the suite's exemption list); tts r85 did not move. ur stays declared unproven and not offered.

tts r85 and ocr r77 are signed cuts: the language-declaration change, packed and measured in one job, archives and records in one commit. ur is declared unproven and not offered; the eleven declared TTS languages are unproven and unmeasured until human listening is done. formats r69 remains an unsigned candidate.
 They said r64, r76 and r69 while
EXPECTED.json had moved to r66, r77 and r72, which is the kind of stale row this
repository is supposed to catch rather than carry.
"""


def next_cut_note() -> str:
    """The note for a later cut, derived from later records and manifests."""
    expected = {
        "engines": {
            "formats-engine": {"cut": "r70", "status": "signed: later"},
            "tts-engine": {"cut": "r86", "status": "signed: later"},
            "ocr-engine": {
                "cut": "r78",
                "status": "unsigned candidate: later",
            },
        }
    }
    manifests = {
        "ocr-engine": {
            "languages": [
                {"tag": "ar", "proven": True, "offered_for": ["image"]},
                {"tag": "ur", "proven": False, "offered_for": []},
            ]
        },
        "tts-engine": {
            "languages": [
                {"tag": "ar", "proven": True},
                {"tag": "fa", "proven": False},
            ]
        },
    }
    return pack.current_cut_note(expected, manifests)


NOTE = next_cut_note()


class CurrentCutNoteTests(unittest.TestCase):
    def test_the_note_is_derived_from_the_cut_being_signed(self):
        self.assertIn("formats r70 (signed)", NOTE)
        self.assertIn("tts r86 (signed)", NOTE)
        self.assertIn("ocr r78 (unsigned candidate)", NOTE)
        self.assertIn("not offered: ur.", NOTE)
        self.assertIn("declared unproven: fa.", NOTE)
        # The previous cut's numbers and language lists do not ride along.
        for stale in ("r69", "r85", "r77", "hi, id, ms"):
            self.assertNotIn(stale, NOTE)

    def test_an_engine_this_job_does_not_sign_stays_in_the_note(self):
        # line-quality r1 was signed outside this pack job (PR #27) and
        # recorded in EXPECTED.json; a note naming only the three cuts
        # this job signs disagreed with the shipped README (pack-scripts
        # red on the signing head).
        expected = {
            "engines": {
                "formats-engine": {"cut": "r70", "status": "signed: x"},
                "tts-engine": {"cut": "r87", "status": "signed: x"},
                "ocr-engine": {"cut": "r80", "status": "signed: x"},
                "line-quality-engine": {"cut": "r1", "status": "signed: x"},
            }
        }
        manifests = {"ocr-engine": {"languages": []},
                     "tts-engine": {"languages": []}}
        note = pack.current_cut_note(expected, manifests)
        self.assertIn("line-quality r1 (signed)", note)
        self.assertEqual(
            pack.signed_cut_sentence(expected),
            "formats r70, tts r87, ocr r80 and line-quality r1 (signed).")

    def test_legacy_paragraphs_are_replaced_not_joined(self):
        readme = pack.replace_current_cut_note(LEGACY, NOTE)
        self.assertIsNotNone(readme)
        self.assertNotIn("tts r85 did not move", readme)
        self.assertNotIn("are signed cuts:", readme)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_START), 1)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_END), 1)
        self.assertEqual(readme.count(NOTE), 1)
        # The historical sentence the old paragraph was glued to survives
        # as its own paragraph.
        self.assertIn("\n\nThey said r64, r76 and r69 while\n", readme)

    def test_a_second_pack_replaces_the_block_instead_of_adding_one(self):
        once = pack.replace_current_cut_note(LEGACY, NOTE)
        twice = pack.replace_current_cut_note(once, NOTE)
        self.assertEqual(once, twice)

    def test_a_duplicated_block_collapses_to_one(self):
        once = pack.replace_current_cut_note(LEGACY, NOTE)
        block = (
            f"{pack.CURRENT_CUT_NOTE_START}\nOLDNOTE\n"
            f"{pack.CURRENT_CUT_NOTE_END}"
        )
        readme = pack.replace_current_cut_note(once + "\n" + block + "\n", NOTE)
        self.assertEqual(readme.count(pack.CURRENT_CUT_NOTE_START), 1)
        self.assertNotIn("OLDNOTE", readme)

    def test_no_anchor_and_no_block_is_a_refusal_not_a_guess(self):
        self.assertIsNone(
            pack.replace_current_cut_note("# nothing here\n", NOTE)
        )

    def test_the_shipped_readme_note_matches_the_records_it_names(self):
        root = Path(__file__).resolve().parents[2]
        expected = json.loads(
            (root / "packages" / "EXPECTED.json").read_text(encoding="utf-8")
        )
        manifests = {
            engine: json.loads(
                (root / engine / "manifest.json").read_text(encoding="utf-8")
            )
            for engine in ("tts-engine", "ocr-engine")
        }
        readme = (root / "packages" / "README.md").read_text(encoding="utf-8")
        note = pack.current_cut_note(expected, manifests)
        self.assertEqual(readme.count(note), 1)
        self.assertEqual(
            pack.replace_current_cut_note(readme, note), readme
        )




class SignedCommitTests(unittest.TestCase):
    """The signed commit carries every file the records describe.

    The signer signs whatever it commits, so a file it wrote or a packer
    wrote for it and it did not commit is a package that reads as signed,
    green and wrong, and nothing downstream can tell. These cases run the
    real main() against a throwaway repository and read the commit it made,
    then make it skip one file and watch the guard refuse.
    """

    def _tree(self, root: Path) -> dict[str, str]:
        """A repository shaped like the pack job's, before the signer runs."""
        (root / "packages").mkdir(parents=True)
        (root / ".github").mkdir()
        archives = {
            "formats-engine.tar.gz": b"formats bytes",
            "tts-engine.zip": b"tts bytes",
            "ocr-engine.tar.gz": b"ocr bytes",
        }
        staged = root / "staged"
        staged.mkdir()
        lines = []
        for engine, (cut, filename) in pack.CUTS.items():
            (staged / filename).write_bytes(archives[filename])
            digest = hashlib.sha256(archives[filename]).hexdigest()
            lines.append(f"{cut} {filename} sha256 {digest} build 1.0.0+test")
        (root / "pack-lines.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        expected = {
            "note": "the authority",
            "engines": {
                engine: {"file": filename, "cut": cut, "build": "1.0.0+old",
                         "sha256": "0" * 64, "job": "old", "line": "old",
                         "status": "unsigned candidate: old"}
                for engine, (cut, filename) in pack.CUTS.items()
            },
            "inputs": {},
        }
        (root / "packages" / "EXPECTED.json").write_text(
            json.dumps(expected, indent=2) + "\n", encoding="utf-8"
        )
        rows = "".join(
            f"| {filename} | {cut}, 1.0.0+old (unsigned candidate) | {'0' * 64} |\n"
            for cut, filename in pack.CUTS.values()
        )
        (root / "packages" / "README.md").write_text(
            "These three rows are the files in this directory and they\n"
            "are copied from EXPECTED.json, which is the authority.\n\n"
            + rows,
            encoding="utf-8",
        )
        (root / "README.md").write_text(
            "The directory holds formats r69, tts r85 and ocr r78 (signed).\n",
            encoding="utf-8",
        )
        for engine in ("formats-engine", "tts-engine", "ocr-engine"):
            (root / engine).mkdir()
            (root / engine / "manifest.json").write_text(
                json.dumps({"languages": [{"tag": "ar", "proven": True}]}) + "\n",
                encoding="utf-8",
            )
        for extra in ("tts-engine/records", "ocr-engine/ocr_engine"):
            (root / extra).mkdir(parents=True, exist_ok=True)
        for path in pack.EXTRA_PATHS["tts-engine"]:
            (root / path).write_text("{}\n", encoding="utf-8")
        for path in pack.EXTRA_PATHS["ocr-engine"]:
            (root / path).write_text("{}\n", encoding="utf-8")
        (root / ".github" / "pack-request.json").write_text("{}\n", encoding="utf-8")
        return {"staged": str(staged)}

    def _git(self, root: Path, *args: str) -> str:
        return self._real_run(["git", *args], cwd=str(root), check=True,
                              capture_output=True, text=True).stdout

    def _repo(self, root: Path) -> dict[str, str]:
        args = self._tree(root)
        self._git(root, "init", "-q")
        self._git(root, "config", "user.name", "t")
        self._git(root, "config", "user.email", "t@example.invalid")
        self._git(root, "add", "-A")
        self._git(root, "commit", "-q", "-m", "before the pack")
        # the packer's own steps run before the signer: they rewrite these, and
        # the signer is what has to carry them into the commit
        for path in ("tts-engine/records/mutation-baseline.json",
                     "ocr-engine/ocr_engine/tests_digest.json",
                     "formats-engine/manifest.json",
                     "tts-engine/manifest.json",
                     "ocr-engine/manifest.json"):
            (root / path).write_text('{"regenerated": true}\n', encoding="utf-8")
        return args

    def _run(self, root: Path, staged: str, drop: str | None = None):
        def shim(command, **kwargs):
            if list(command[:2]) == ["git", "push"]:
                return subprocess.CompletedProcess(command, 0, "", "")
            if drop and list(command[:2]) == ["git", "add"]:
                command = [part for part in command if part != drop]
            if list(command[:2]) == ["git", "add"]:
                done = self._real_run(command, capture_output=True, text=True, **{
                    key: value for key, value in kwargs.items()
                    if key not in ("capture_output", "check")
                })
                if done.returncode != 0:
                    raise AssertionError(f"git add failed: {done.stderr}")
                return done
            return self._real_run(command, **kwargs)

        with mock.patch.object(pack.subprocess, "run", side_effect=shim), \
                mock.patch.object(pack, "ROOT", root), \
                mock.patch.object(sys, "argv",
                                  ["pack_sign_commit.py", "--staged", staged,
                                   "--run-id", "1", "--head", "a" * 40]), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = pack.main()
        return code, err.getvalue()

    def setUp(self):
        self._real_run = subprocess.run
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "repo"
        self.root.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_the_signed_commit_carries_every_engine(self):
        staged = self._repo(self.root)["staged"]
        code, err = self._run(self.root, staged)
        self.assertEqual(code, 0, err)
        committed = set(
            self._git(self.root, "ls-tree", "-r", "--name-only", "HEAD").split()
        )
        self.assertEqual(
            self._git(self.root, "status", "--porcelain").strip(), "",
            "the signer left something uncommitted",
        )
        for engine, (cut, filename) in pack.CUTS.items():
            with self.subTest(engine=engine):
                self.assertIn(f"packages/{filename}", committed)
                self.assertIn(f"{engine}/manifest.json", committed)
                for extra in pack.EXTRA_PATHS[engine]:
                    self.assertIn(extra, committed)
        for shared in pack.SHARED_PATHS:
            if shared == ".github/pack-request.json":
                # the marker is the request, and the signed commit consumes it
                self.assertNotIn(shared, committed)
                self.assertIn(
                    shared,
                    self._git(self.root, "show", "--name-only", "--format=", "HEAD"),
                )
            else:
                self.assertIn(shared, committed)

    def test_write_lf_writes_lf_bytes_whatever_the_text_carries(self):
        """Windows writes text mode and this repository is `* -text`.

        A file the signer writes there keeps its CRLF, is committed with it,
        and then reads as a whole-file change against every earlier cut: on
        the language-declaration branch that was 3522 insertions and 3049
        deletions against main, almost all line endings, which is a diff no
        reviewer can see a change in.

        This case is on the bytes rather than on a run of main(): a write on
        Linux does not translate, so an end-to-end case here would pass with
        the normalisation removed and would be measuring nothing.
        """
        target = self.root / "written.md"
        pack.write_lf(target, "one\r\ntwo\r\nthree\r")
        self.assertEqual(target.read_bytes(), b"one\ntwo\nthree\n")

    def test_the_root_readme_sentence_follows_the_cut_table(self):
        """The sentence names the cuts, so it is derived and not a literal.

        The last cut left README.md saying tts r86 and ocr r79 while the
        table said r87 and r80: a literal goes on saying the old numbers in
        silence, which is the same defect as a record naming a stale head.
        """
        staged = self._repo(self.root)["staged"]
        code, err = self._run(self.root, staged)
        self.assertEqual(code, 0, err)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        sentence = (
            f"formats {pack.CUTS['formats-engine'][0]}, "
            f"tts {pack.CUTS['tts-engine'][0]} and "
            f"ocr {pack.CUTS['ocr-engine'][0]} (signed)."
        )
        self.assertIn(sentence, readme)

    def test_a_readme_without_the_sentence_is_a_refusal(self):
        staged = self._repo(self.root)["staged"]
        (self.root / "README.md").write_text("no cut sentence here\n", encoding="utf-8")
        code, err = self._run(self.root, staged)
        self.assertEqual(code, 1, err)
        self.assertIn("no signed-cut sentence", err)

    def test_every_engine_declares_what_else_it_signs(self):
        self.assertEqual(set(pack.CUTS), set(pack.EXTRA_PATHS))

    def test_the_guard_reds_when_the_add_skips_a_file(self):
        staged = self._repo(self.root)["staged"]
        before = self._git(self.root, "rev-parse", "HEAD").strip()
        skipped = pack.EXTRA_PATHS["tts-engine"][0]
        code, err = self._run(self.root, staged, drop=skipped)
        self.assertEqual(code, 1, err)
        self.assertIn(skipped, err)
        self.assertIn("would not carry", err)
        self.assertEqual(self._git(self.root, "rev-parse", "HEAD").strip(), before)


class LfPathsTests(unittest.TestCase):
    """The normaliser the pack steps call, on the shapes it has to answer."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, *paths):
        return subprocess.run(
            [sys.executable, str(Path(pack.__file__).with_name("lf_paths.py")),
             *paths],
            capture_output=True, text=True,
        )

    def test_a_crlf_file_comes_back_as_lf(self):
        target = self.root / "manifest.json"
        target.write_bytes(b'{\r\n  "build": "x"\r\n}\r\n')
        done = self._run(str(target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(target.read_bytes(), b'{\n  "build": "x"\n}\n')
        self.assertIn("LF: ", done.stdout)

    def test_an_lf_file_is_left_alone_and_says_so(self):
        target = self.root / "manifest.json"
        target.write_bytes(b'{\n  "build": "x"\n}\n')
        done = self._run(str(target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("already ended in LF", done.stdout)

    def test_check_mode_names_a_file_that_carries_crlf(self):
        """The check does not rewrite: the build identity is computed over
        these files, so a rewrite after generation leaves the manifest naming
        a build the tree no longer has. It refuses and names the file."""
        target = self.root / "manifest.json"
        target.write_bytes(b'{\r\n  "build": "x"\r\n}\r\n')
        done = self._run("--check", str(target))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(str(target), done.stderr)
        self.assertEqual(target.read_bytes(), b'{\r\n  "build": "x"\r\n}\r\n')

    def test_check_mode_passes_an_lf_file(self):
        target = self.root / "manifest.json"
        target.write_bytes(b'{\n  "build": "x"\n}\n')
        done = self._run("--check", str(target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ends in LF", done.stdout)

    def test_a_missing_file_is_a_refusal_not_a_silent_pass(self):
        done = self._run(str(self.root / "absent.json"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("could not be read", done.stderr)

    def test_no_argument_is_a_refusal(self):
        done = self._run()
        self.assertEqual(done.returncode, 1)
        self.assertIn("usage:", done.stderr)


if __name__ == "__main__":
    unittest.main()
