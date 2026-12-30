# The two refusals, and what turning them on needs

Two behaviour changes were held out of the #11 re-cut because a re-cut changes
no behaviour and re-signs no artefact. This is the record of what they are, what
refused them, and what a change of their own has to touch. Nothing here is
decided except the fact that they need one change, not two.

## What they are

1. **Explicit provider.** A dub job that names no provider is refused with
   `provider_not_specified` instead of falling back to Edge.
2. **Consent.** A call that would send subtitle text to an online service is
   refused with `privacy_consent_required` until consent is affirmed for that run
   or found on record for that provider.

Both are in the branch history of `fix/tts-explicit-provider` and in neither
main nor the shipped tts package. What is on main is the record and the
plumbing: `privacy.py` with the notice text, `record_consent`/`revoke_consent`,
the per-provider record, `consent_granted`, and the explicit-provider parameter.

## What refused them

- The layer's own signed test dubs without naming a provider
  (`engine-link/tests/test_real_engines.py::test_the_jobs_that_work_on_the_current_engines`),
  which is why `engine-link` went red with `('dub', [{'code':
  'provider_not_specified', ...}])`.
- The gate's harness runs a job that names no provider and affirms no consent
  (`conformance/conformance/probe.py`, `_do_run`), so the consent gate refuses
  before the engine writes anything, and `c08_state_isolation`
  (`conformance/conformance/checks.py:904-910`) reads an empty state directory:
  "nothing was written into ...gate-state-tts-...".
- Both artefacts are signed: the layer by `engine-link/INVENTORY.sha256`, the
  gate by the archive `conformance/GATE-ARCHIVE.txt` names. A re-cut may not
  edit either, which is what "content differs from the signed inventory" was
  saying.

## What the bump is

**Gate.** A new gate version. `spec.GATE_VERSION` is 1.4.9 today and the gate
job prints it beside the archive hash. The harness change is in `_do_run`: the
candidate job's options must name a provider and affirm consent
(`online_consent: true`) so the run the gate judges is an affirmed one, and the
catalogue call it makes for the capability answer needs the same. Because that
is the gate's own driver, the archive changes: a new version, a new file in
`conformance/gate-archive/`, and a new sha256 in `GATE-ARCHIVE.txt`. Whether the
version is a patch (1.4.10) or a contract-text change (1.5.0) is Aasem's call:
the first says the gate's driver changed, the second says the contract now
carries the consent rule. The branch's own `DESIGN.md` filed the network-probe
version of this as a 1.5 item.

**Layer.** The layer's test has to name a provider, which edits
`engine-link/tests/test_real_engines.py`, so `engine-link/INVENTORY.sha256` must
be re-signed with the new hash of every file it lists that changes, and
`PROVENANCE.json` with it. That re-sign is the layer's, not a branch's.

**Package.** Turning the refusal on changes `tts_engine/privacy.py`,
`providers/edge.py` and `providers/__init__.py`, so the tts package is cut again
- r82, with a new build and a new sha256 - and that cut needs its own attestation
line and its own judging run before anyone signs it.

The three artefacts are one change because each describes the others: the gate
archive's hash goes in `GATE-ARCHIVE.txt`, the layer's in `INVENTORY.sha256`,
and the package's in `packages/EXPECTED.json`. Cutting one without the others
leaves a signed thing describing bytes that no longer exist.

## The sentence to keep

The refusals are safe to turn on when every signed artefact that exercises a dub
- the gate's harness job and the layer's test - names a provider and affirms
consent, so each does what the app will do, and the tts package that refuses is
cut and attested after them rather than before.
