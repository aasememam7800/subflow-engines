# What this build exercised — gate 1.2.1, contract v1.2

**The three real engine packages were not available to this build**, so nothing
here is a claim about them. What was exercised is the gate itself, against the
fixtures it ships:

- `report.txt`, `report.json`, `report.md`: a run against
  `conformance/fixtures/reference` — 17 checks, 17 pass, verdict PASS. That is
  the conformant fixture, not a product engine.
- `selftest.txt`, `selftest.json`: 49 cases, all as expected. The reference
  passes all seventeen checks; each broken variant fails its own check and
  nothing else, including the eight for contract 1.2's output rules and the two
  fault injections into the gate itself (`--router-mode naive`,
  `--input-shape mapping`).
- The pass cases that keep the new rules honest: `reference-two-kinds` (text and
  structured from one content), `reference-two-languages` (audio in two
  languages), `reference-primary-and-alternate` (one file primary, a second
  format beside it), `reference-two-alternates` (primary wav with mp3 and flac
  alternates) and `reference-unmeasured-cost` (a cost the engine has not
  measured, and says so).
- **Unexercised on this platform:** the case fold in c16's containment rule.
  `os.path.normcase` is a no-op on POSIX, so a case-only escape cannot be built
  on the Linux run. The assertion is present and unexercised here, which is not
  the same as passing; the Windows runner exercises it.

The 1.0.4 run against the real engines is kept below as history. It was not
re-run, because the engine packages are not here, and none of its findings have
been re-checked against contract v1.2.

---

# What the engines pass and fail under CONTRACT v1.0 — gate 1.0.4 (history)

Run: TTS `0.4.0` (archive `8fe3b9e0`), formats-engine `1.3.2` (r6, provisional,
not a baseline), OCR absent by design. One real job per engine; nothing in either engine was
changed. `report.txt` is the run, `report.json` the same for a machine,
`selftest.txt` the proof that every check can fail.

**Fleet: 18 checks pass, 8 fail, 1 engine absent.** TTS 13 pass / 0 fail on
`8fe3b9e0`; formats r6 5 pass / 8 fail (provisional).

## TTS 0.4.0 (8fe3b9e0) — 13 pass, 0 fail

Every check passes: the three calls with the contract's keywords and no network
for `capabilities(live=False)`, required fields including a licence with a
LICENSE and `state {store, key, files}`, envelopes with all three bases, a
manifest equal to what the code generates, cost arithmetic recomputed from the
published sample values `[117.9, 172.8, 131.5]`, declared flags, state isolation,
a run result whose damaged output comes back `verified: false` with the reason in
`errors`, the registered schema exemption, routing, provenance resolving on every
measured envelope, and a refusal with nothing written when no state location is
given.

`not_applicable` now carries only `limits.max_minutes` and `languages[].voices`;
everything else moved to `scope_excluded` with a reason.

## formats-engine 1.3.2 (r6, provisional) — 5 pass, 8 fail

Pass: c03 envelopes, c05 manifest from code, c07 flags, c10 schema exemption,
c11 routing.

Fail: c01 (`on_progress` instead of `progress`; no `live` parameter), c02 (no
`expiry_rule`, no `cost_rule`, `licence.path` null, 158 cost rows missing
`expired`/`usable`/`cost_state`/`note`/`tolerance`/`samples` and `cost` is three
envelopes instead of one), c04 (`costs.probe` is a scope declaration sitting in
`not_applicable`), c06 (no range, no samples), c08 (cannot start from the state
directory; relative `state.files`; writes nothing there), c09 (no `size_bytes`, no
`readback`), c12 (316 measured envelopes with no `sample_ref`), c13 (constructs
and runs with no state location, defaulting to `data/` beside its code).

## The gate itself

`selftest.txt`: 23 cases, all as expected. The reference engine passes all
thirteen checks and exercises the whole contract on the default path: three
basis values, a cost row with `secondary_costs`, a nested registered schema, a
scope declaration in `scope_excluded`. `reference-image-only-engine` is an engine
whose only input is a PNG: the harness writes a real image, the run happens, and
the corruption test is exercised. Each broken variant fails exactly its own
check.
