# The read-back, for every commit made through the editor

Why this file exists: GitHub's file editor rewrites some whitespace when it takes bulk input.
On 2026-12-27 it collapsed two leading spaces in `conformance/baselines/README.md` (commit
73c2524), which in Markdown cost the alignment of two rows and nothing else, and was fixed in
d5e34c7. The same behaviour in a `.py` file is a syntax error and in a `.json` file is a
broken document. A Windows run that checks out such a tree would then be a measurement of a
tree nobody wrote.

So a commit made through the editor is not finished until the tree at that head has been read
back. A commit made by git in a working copy does not need this, because the working copy is
the thing the tests were run in.

## Which commits came through the editor

Read the committer field, not anyone's memory:

```
git log --format='%h | %an <%ae> | %cn <%ce>' origin/main..HEAD
```

- `committer GitHub <noreply@github.com>` - made in the web editor. The author is the account.
- `committer Instinct Agent <agent@instinct.com>` - made by git in a working copy.

## The read-back, in order

Run it against the head that was just committed, not against the copy the content was typed
in.

1. Clone fresh and check out the head. A working copy can carry caches, uncommitted edits, or
   a corrupt object pack, and none of those are evidence about what was committed.

   ```
   git clone https://github.com/aasememam7800/subflow-engines.git se-readback
   cd se-readback && git checkout -q <head sha>
   ```

2. Diff the clone against the working copy the content was written in. The only expected
   differences are caches: `.git`, `__pycache__`, `.pytest_cache`, `.cache`. Anything else is
   a difference between what was committed and what was written.

   ```
   diff -r --exclude=.git -q <clone> <working copy>
   ```

3. Compile every Python file. Expect exit 0 and no file refused.

   ```
   python3 -m compileall -q <clone>
   ```

4. Parse every JSON document under the clone, skipping `.git` and `.shipped`.

5. Parse the workflow YAML, `.github/workflows/*.yml`.

6. Read the committed content of the file that was edited and compare it against the text that
   was composed, not against the file it was typed from. The editor is the thing under
   suspicion, so the file it produced is not its own reference.

## The read-back recorded at 51938ba, 2026-12-27

Done from a fresh clone, against the working copy the content was written in:

- `diff -r --exclude=.git` reported only `.pytest_cache`, `.cache` and `__pycache__`
  directories. Every tracked file was byte-identical, including
  `.github/workflows/windows.yml`, `.github/scripts/expected-steps.json`,
  `.github/scripts/windows_checklist.py` and `ocr-engine/tests/test_windows_contract.py`.
- `python3 -m compileall` over the whole tree: exit 0, no file refused.
- 31 JSON files, 0 that fail to parse.
- `.github/workflows/windows.yml` parses as YAML.

## First worked use, 2026-12-27

The procedure was written and then needed on the same night. A browser lease dropped with
the workflow editor open and nothing committed; the commit was redone from scratch, and the
read-back is what proves nothing was half-committed: the committed file was byte-identical to
the file that was composed, compileall was exit 0, all 31 JSON documents parsed and the
workflow parsed as YAML. Without it, "the lease dropped" and "the lease dropped after a
partial write" would look the same from the outside.

## The rule

A green CI run is a statement about the tree it checked out. Only the read-back says which
tree that was.
