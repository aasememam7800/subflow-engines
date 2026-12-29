# Where the evidence for this cut lives

This is the dev cut for the shipped archive

    ocr-engine-1.0.0-shipped.tar.gz
    sha256 6d58d46a2543eebed6649cb61aa783bd3bb70d4c034db1b2ceba472428b90e28
    33581864 bytes
    build 1.0.0+b4e666e0f43f

SUITE ON THE SHIPPED ARCHIVE: this line is written from SUITE-ON-ARCHIVE.json
when that report exists, and says so plainly when it does not. The counts below are
over the archive named above and nothing else; the seven skips are named with their
reasons in that report, and no sentence here claims the suite passes without them.
No suite-on-archive run is recorded for these bytes.
The shipped archive carries its own suite, the built pages those tests read,
and the tools they import, so a reader can run them without anything copied in
from elsewhere. What it does not carry is the dev-only corpora - the nine-model
set, the page cache and the English video - so the tests that need those skip
with a reason rather than passing. The two cuts are tied by content, not by
assertion: the shipped members are byte-identical inside this tree, and the
build hash above is computed from the same shipped files this cut carries.

This cut is not part of the package. It is not in the manifest's shipped_paths,
and a path declared there that the shipped archive does not carry is a finding.
Re-running tools/make_dist.py on a bare extract of this tree reproduces the
shipped archive byte for byte, which is what lets a reader who holds this cut
check the archive they hold.
