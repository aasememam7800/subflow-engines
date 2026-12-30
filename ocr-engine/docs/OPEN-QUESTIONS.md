# Open questions, written down so they are decided rather than drifted into

## Who owns a half-written output

Two jobs with the same `job_id` and the same `outputs_dir` can both pass the
`output_exists` check, both write, and then the failure path removes both final paths -
so a job that wrote nothing deletes a job that wrote everything. The same question sits
under cancellation: a read stopped mid-page leaves whatever it had written.

Two rules would fix it, with different failure modes under a crash:

- **A lock file per (outputs_dir, stem)**, taken before the existence check and released
  at the end. Two jobs cannot overlap at all. Under a crash the lock outlives the
  process, so the next job must be able to tell a stale lock from a live one - by pid
  and start time, or by an age after which it is taken over. A wrong takeover corrupts
  two writers; a lock that is never reclaimed blocks the id until someone removes it.
- **A unique part name per job, and removal only of what this job created.** No
  coordination, no stale state, and a crash leaves a part file that the next run
  ignores. The cost is that the last writer wins silently, and `output_exists` becomes
  advisory rather than a guarantee - two jobs both report ok and one result is lost.

The first buys an exclusive id at the price of a recovery rule; the second buys
simplicity at the price of a lost result. Neither is right for every caller.

Whoever answers this should know it also answers a second cost. A cancelled read
returns `outputs: []` today, so a person who cancels a two-hour video loses every cue
the engine had already recovered: outputs are written after the last frame, not as the
read goes. Delivering the partial reading means writing a part file per job and
promoting it at the end - which is the same mechanism the second option here needs, and
the same place the promotion rule has to be decided. So the two questions are one:
choose how a job's outputs are named and promoted, and both the overlap and the cancel
cost are settled by that one rule.

## What `auto` does when a declared language's model is absent

- **Fail with `model_missing`**: the caller learns at once that the page it gave cannot
  be read in full, and the app can offer to fetch the model.
- **Warn and continue**: the read returns what it could, with a warning naming the
  missing model, and the caller decides.

The second is friendlier and the first is harder to ignore; it is an app-visible
choice, so it is not made here.
