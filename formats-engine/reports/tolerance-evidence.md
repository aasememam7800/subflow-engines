# Why the tolerance has a floor

The tolerance a cost publishes is `max(half the spread, half the median)`. The
floor is there because the spread of three runs does not measure the thing a
reader of the number cares about: how much the same conversion costs on the
same machine at another moment.

Evidence, from the independent review of r11 (2026-12-26), re-measuring the
published rows on the same idle machine minutes after the audit:

| observation | result |
| --- | --- |
| widths of the 158 verified rows | min 0.000 s, median 0.001 s, max 0.042 s |
| rows with a zero-width sample set | 72 of 158 |
| idle re-runs outside the zero-width range | 61 of 120 (51%) |
| second idle pass outside that range | 21 of 30 (70%) |
| the subtitle row published as 0.006 s | every idle re-measurement read 0.005 s |
| under six competing processes | 120 of 120 outside, at 9x to 84x the published number |

So a zero tolerance is not a precise number, it is a claim that any variation
is a defect. The floor keeps an idle machine inside the published range while
still firing on the loaded one, and a row whose samples are still zero-width
after the floor is published as `cost_state: unknown` rather than as current.

The figures are the reviewer's, not this build's own measurement: this build
records them here so that the sentence in `tolerance_rule` points at the
observation behind it rather than asserting a percentage with no record.
