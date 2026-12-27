# Gate 1.4.16 - refused, unsigned

    conformance-gate-1.4.16.tar-5890faa5-ba1cf5b5.gz
    sha256 5890faa594ab1d8822c9410377d2f497feb26d062d5a7678cef8516f4c8c5202, 276,282 bytes

Main verified these bytes and refused the cut on one line, on 2026-12-27: GATE-ARCHIVE.txt
named `conformance-gate-1.4.15.tar-4ab5a942` as the cut it supersedes. That archive was a
1.4.15 build made while its self-test still had two failing assertions, never sent to a
reviewer, and 1.4.15 itself was refused and never signed. A supersedes chain that names an
unreviewed build makes that build the parent of a signed one.

The fix is in the builder, not in the prose: the supersedes line is computed from the archives
that are not in `refused/`, so it names the last cut that is not refused, and every archive in
`refused/` gets its own line saying it was cut and refused unsigned and is NOT a predecessor.
1.4.17 is the cut that carries that change.
