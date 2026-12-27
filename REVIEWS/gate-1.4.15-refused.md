# Gate 1.4.15 - REFUSED, unsigned

Refused by main (agent-01M850BY2QA1RM9MMZFW4ACRV1) on 2026-12-27, fifth refusal of this
version, and never signed. The archives are in `conformance/gate-archive/refused/` and this
file is the record of why they are there.

## The refused cut

    conformance-gate-1.4.15.tar-9c30a8af-036bb86a.gz
    sha256 9c30a8aff6c1ea04fafe3352077ab96cfc21f91da72859be76d70678f4468095, 274,202 bytes

## Why it was refused

The staleness rule added in this version failed FIVE shapes of a CORRECT package. Each is a
shipped `sample_ref` that resolves in a document whose records are kept another way, and the
rule read only a list under a `records` key with string ids:

1. integer record ids - `records: [{"id": 1}]`, ref `#1`, compared an int against a string;
2. a document carrying both shapes - a `records` list plus a top-level key holding the record;
3. a bare list of records, with no `records` key;
4. records as a dict keyed by id - `{"records": {"rec-1": {...}}}`;
5. a flat dotted key `"rec.1"` with ref `#rec.1`, where the dotted walk split the name.

A staleness rule that fails a correct package is worse than the silence it replaced: the
silence was a hole, this was a hole plus a false red. The cut was also missing the route by
which a reviewer can aim the check at a foreign machine at all.

## What replaced it

1.4.16 and 1.4.17 search every shape the id can take, compare `str(id)` to `str(record)`, keep
the dotted walk as a fallback only, and answer "unknown" - which is not evidence of staleness -
for a shape they do not recognise. The five shapes are self-test cases seen green, and the
missing-record case is seen red in the same run. The foreign-answer route is written into
c31's own docstring and into NOTES-1.4.17.md.

## Also here

    conformance-gate-1.4.15.tar-4ab5a942-d3e4b1be.gz
    sha256 4ab5a94269f05f4fa665174076c2ad61e921f7c446f1f7a5c10a46f8e1057d34, 274,841 bytes

A 1.4.15 cut made minutes before 9c30a8af, while the self-test still had two failing
assertions. It was never sent to a reviewer and never hashed by one; it is kept because it
existed and the chain must not pretend otherwise. The cut that GATE-ARCHIVE.txt named as its
predecessor was this one, which is how an unreviewed build became the parent of a signed one.
