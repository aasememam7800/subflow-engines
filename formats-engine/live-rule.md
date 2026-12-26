# `live`: the definition, with the ruling applied

`live` declares where the volatile facts in an answer come from. It is not a
permission, a mode of the engine, or a promise that a network was used.

## The declaration

The manifest carries one required field, `live_volatile`: the list of field paths
whose values may differ between `capabilities(live=False)` and
`capabilities(live=True)`. It may be empty, and an empty list is the engine's claim
that `live` changes nothing. There is no separate `live_effect`: one mechanism, and
an empty set is a claim that can be tested.

`live` itself may always differ and is never listed.

## What may differ

- Only the paths in `live_volatile`.
- In practice those are the values that describe the outside world at the moment of
  asking: the availability of a voice, format, language or provider; a provider's
  current limit; the identity of a provider-side resource (a voice id, a model
  version); and entries added to a list the manifest declares as discovered.

## What must not differ

- The set of keys and their types at every level: the same schema.
- The identity and declaration fields: `contract_version`, `engine`, `version`, `id`,
  `kind`, `operations`, `accepts`, `produces`, `languages`, `resources`, `licence`,
  `entry`, `limits`, `state`, `streaming`, `translates`, `cancellation`,
  `min_samples`, `cost_rule`, `verification_rule`, `does_not_establish`, and every
  `not_applicable` entry (the same nulls, the same reasons).
- The meaning of any rule: `usable`, `cost_state` and `expired` keep their
  relationships. A live call may update a measurement, never the arithmetic.
- The error code for the same condition.

## What makes a difference evidence of a live path

1. The difference is confined to `live_volatile`, and
2. every changed number carries provenance naming the live call (`sample`, `source`,
   `measured_at`, or `basis` moved with it), and
3. with the network blocked, `live=True` either fails with a named code or answers
   with `live: false`. It must not return the snapshot while claiming `live: true`.
4. `live=False` never touches the network, which c01 already enforces by running it
   with the network blocked; a check that needs the network must not be able to
   weaken that, so this is a separate pass with `--allow-network`.

## The check, and it fails in both directions

- A difference outside `live_volatile` is a finding.
- A path declared in `live_volatile` that does not differ between the two answers is
  also a finding: an engine declaring volatility it does not have is a claim pointing
  at nothing.
- A missing or unreadable `live_volatile` is a finding: the declaration is required.
- A changed number without provenance is a finding.

One direction alone would pass an engine that declares everything volatile and
changes nothing, which is the engine this rule exists to catch.

## Across the fleet

The same rule runs on all three. A field volatile in one engine must be volatile or
explicitly not-applicable in the other two; that is what makes it one meaning of
`live` rather than three.
