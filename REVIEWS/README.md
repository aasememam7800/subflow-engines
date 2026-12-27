# Reviews of signed cuts, as their reviewers wrote them

One file per signed cut: `REVIEWS/<engine>-<cut>.md`. The text is the reviewer's verdict as the
reviewer wrote it. It is not summarised, not cleaned up, and no verdict is added here: a
directory that holds only verdicts somebody agreed with is not a record.

Why this exists: `packages/signed/<engine>.json` needs a durable locator for the signature, and
a verdict that lives only in an agent conversation is not durable - it cannot be read by someone
who was not there, which is the only test a locator has to pass. The locator in that file is
this path plus the commit it landed in.

Files are added when a verdict arrives. Nothing is written here in advance of one.

## Refusals are kept here too

A refusal sits beside the signatures. If the directory held only signatures, a reader who found
the r73 refusal would take it for the current state of that engine; with both kept, the record
shows which cuts failed and why. When a later cut supersedes a refusal, its file carries one
line naming the refusal it supersedes and that path.
