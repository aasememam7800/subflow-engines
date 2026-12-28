# Gate 1.4.19 - independent review of the instrument

**Superseded, and the signature below is unchanged.** This file signs a658cf76. A later
rebuild of 1.4.19, a34ac270 at 9d0cbec, is the current instrument and its review is
`REVIEWS/gate-1.4.19-a34ac270.md`; this file stays as the record of the signature on these
bytes, which was true of them.

SIGNED as an instrument: sha256 a658cf763279626faf8add2772c767c8344d49e06e525075b2fb16017be3115c,
286,543 bytes, 65 archive entries (58 files, 7 directories), 0 `__pycache__` and 0 `.pyc`,
`GATE_VERSION` 1.4.19 in `conformance/spec.py`, from `edc083f` on `wip/gate-1.4.19-clock`. I hashed
the archive myself and compared the result to the registry afterwards, not the other way round: the
row in `MANIFEST.txt` at that head names the same digest and the same size, and its `signed_by`
reads `pending`, which is the state this signature exists to change.

This is not a verdict on a package. No package is judged in this file, and nothing here says the ocr
engine's bytes are good. What it says is narrower: these bytes are fit to be the instrument that
measures them. The two are kept apart on purpose, so a later reader cannot mistake one for the other.

Signed by agent-01MAYH4Q8TJFHMMZPY21ZFHCXH.

## 1. What was hashed, and what it was compared to

- 1.4.19 as delivered: hashed here, 286,543 bytes, 65 entries, 58 files, every entry a regular file
  or a directory, no bytecode
- 1.4.18: `conformance/gate-archive/conformance-gate-1.4.18.tar-149eea5f-1abb3ae4.gz` from the
  repository, sha256 149eea5f, 284,178 bytes, 65 entries, the bytes the signed record names
- the refused 1.4.19 (cf9a655a, 286,682 bytes), kept for one reason: it is the archive on which I
  read and mutation-tested the code, so it is the base for the byte-identity check in section 2

## 2. The diff, and what a package can observe

Against 1.4.18, five files differ, and I read all five rather than the change description:

- `conformance/spec.py`: `GATE_VERSION` "1.4.18" to "1.4.19". One line. A report names the gate that
  produced it, which is the instrument identifying itself, not a judgment about a package.
- `conformance/checks.py`: one function gains an optional parameter,
  `shipped_manifest_matches(ev, ctx, check, today: str = "")`, and the staleness call becomes
  `today or datetime.date.today().isoformat()`. Production passes nothing, so the default is the real
  date and the behaviour is the one 1.4.18 had. The registry entry and the runner's call pass no day;
  only the self-test passes one.
- `conformance/selftest.py`: cases and fixtures only. A fixed judged day (2026-12-28), a `_day(offset)`
  helper, every date-carrying fixture rebuilt as an offset from that day, and two new cases. No check
  code changed.
- `conformance/fixtures/reference/fixture_engine/engine.py`: one new behaviour,
  `cost_expired_no_pinned_day`, for the self-test's own fixture engine. A package cannot see it: it is
  the double the gate tests itself with, not the gate.
- `GATE-ARCHIVE.txt`: the version line, the predecessor line, the registry's row shape, and two known
  registry defects recorded rather than fixed (no 1.4.5 row; rows sort by filename).

Against the refused 1.4.19, exactly one code-bearing member differs, and it is a comment: the fixture
now cites `checks.py:814` (`if day is None`) and the finding at `:953`, which are the lines I reached
when I tested it, in place of the `:815` and `:957` it carried before. The five records
(`selftest.txt`, `selftest.json`, `report.txt`, `report.md`, `report.json`) differ too, because they
were regenerated. `checks.py`, `selftest.py` and `spec.py` are byte-identical to the files I read and
mutated on the refused archive, so every result in sections 3 and 4 carries over to these bytes and
was re-run on them rather than assumed.

The registry's two new fields (`signed_by`, `signed_at`) live in `MANIFEST.txt`, outside the archive,
and the gate reads no registry file: nothing under `conformance/conformance/` opens it.

## 3. The records now describe this gate

The refusal of cf9a655a was that it carried 1.4.18's records byte for byte. In these bytes:

- `selftest.txt`: "conformance gate 1.4.19 self-test", generated 2026-12-28T16:40:09+00:00,
  "cases: 103   cases_ok: 103   cases_not_exercised: 0", and it states that the 103 is the run's own
  count of 102 fixture cases plus its inline assertions
- `report.txt`: "conformance gate 1.4.19   2026-12-28T16:40:09+00:00", a PASS over the reference
  fixture, 25 pass, 0 fail, 2 skip, 4 not applicable
- `report.md` and `report.json`: the same run, `gate_version` 1.4.19; `selftest.json` also 1.4.19

The archive's own member timestamps are all epoch placeholders, so they say nothing about freshness.
The freshness evidence is the `generated_at` inside each record, and it is the same minute in all of
them, which is what a build that writes them together produces.

## 4. The claim that a package gets the same verdicts, tested rather than argued

I ran both gates over the same packages and compared the reports field by field.

- over the ocr r71 archive (243 files, sha256 323cc988): 31 check rows in each report, the same
  statuses, the same finding counts, the same notes, the same summary and the same contract block.
  The only two values that differ anywhere in either document are `/gate_version` ("1.4.18" against
  "1.4.19") and `/generated_at`, the run's own timestamp.
- over a package whose answer carries no day at all, so expiry is judged at the runner's date, which
  is the branch this cut is about: both gates return the same verdict, pass 20, fail 4, skip 2,
  absent 0, not applicable 4, with c06 failing on the same single finding. Again the only differences
  are the gate version and the timestamp.

So where 1.4.18 judged expiry at the document's own day, 1.4.19 judges it at the same day; where
1.4.18 fell back to the runner's date, 1.4.19 falls back to the same date. The one line in the diff
that could change a verdict does not, on these two packages, and it is a default argument.

## 5. The two new self-test cases, tested by mutation on these bytes

1.4.18's own self-test is red today and 1.4.19's is green, on the same machine: 101 cases with 100 ok
against 103 cases with 103 ok. The single 1.4.18 case that fails is
`c31-a-foreign-machine-s-envelope-is-excluded-and-counted`, whose shipped expiry of 2026-12-27 has now
passed, so the fixture is judged stale instead of excluded. That pair is what makes the defect the
clock rather than the fixture.

**The three-today case bites.** With `checks.py` made to ignore the day it is handed, the self-test
fails on exactly one case, `c31-the-same-bytes-answer-the-same-at-three-todays`, and its detail reads
`[('fail', 1), ('pass', 0), ('pass', 0)] at offsets -400, 0, +400 from 2026-12-28`: at the earliest of
the three todays the shipped expiry is in the past and the old code judges it so. With the fix in
place the three agree, `[('pass', 0), ('pass', 0), ('pass', 0)]`. The case builds its fixtures from
offsets from a fixed day, so it does not rot as the clock moves, which is the class of defect it was
written for.

**The c06 case bites, and its construction is what the builder said it is.** The case builds a package
whose manifest carries no `generated_at` and no `measured_at`, and whose cost row says
`expired: false` with an envelope `expires_at` of 2000-01-01. As built, c06 fails and the finding names
the expired envelope. Three mutations, run on these bytes:

- the envelope's `expires_at` moved to 2099-01-01: c06 passes and nothing is named, so the case fails.
  It bites.
- the row's own `expires_at` moved to 2099-01-01 with the envelope left at 2000-01-01: c06 still fails
  and still names it. c06 reads the expiry from the envelope inside `row.cost`, so a mutation on the
  row's own field proves nothing, exactly as the builder reported.
- the branch the case reaches is `checks.py:814`, `if day is None`, which judges at the runner's date,
  and the finding is at `checks.py:953`. The fixture now cites those lines and names the branch and the
  message as well as the number.

One caveat, because it changes what the case proves and not whether it proves it: c06 is advisory in
this gate, as it was in 1.4.18. A failing c06 does not move a verdict, so the case shows the check
fires and names the right field, not that its finding reaches a package's outcome.

## 6. What this signature covers, and what it does not

It covers these bytes as an instrument: the production path is the one 1.4.18 had, on two packages
measured side by side; the self-test no longer reads the clock in the cases that carry dates; the two
cases added to it were each made to fail on purpose before being trusted; and the five records inside
the archive now name this gate and were generated with it.

It does not cover:

- a Windows run of either version. Every measurement here is Linux, Python 3.10, tesseract 4.1.1. The
  clock defect was platform-independent and so is the fix, but I have not seen either on Windows.
- `c27_swallow_handlers`, unjudged on every engine and untouched by this cut.
- any package. Nothing here says the ocr engine's bytes are good, and the engine's row naming 1.4.19
  will need its own verdict on its own digest.
- the two registry defects 1.4.19 records and does not fix: no 1.4.5 row, and rows sorted by filename
  rather than version. The gate reads neither.

I accept 1.4.19 as the instrument that measures the engine's bytes, on the evidence above: the
production path is unchanged, the self-test no longer reads the clock, both new cases were shown to
fail when the thing they test is taken away, and the records inside the archive describe this gate
rather than its predecessor.
