# c5t-trace

Plan stage 11: traces with the worst violation marked, opened in Rerun from the gallery.

    c5t-trace worst run.csv --rule rule.toml --rrd run.rrd

- Reads a trace CSV (a `t` column in seconds, then signals) and a `[rule]`:
  `kind = "limit"` (a `signal` with `max` and/or `min`) or `kind = "response"` (after the
  trigger, the response within `deadline_s`, the same rule as the eCVT re-engage check).
- Prints the worst point: its time, the margin (negative = outside the rule) and a label.
- With `--rrd` and rerun-sdk installed, saves every column as a series over time, plus the
  worst point as a red log line and a margin marker. The Rust gallery lists `.rrd` files and
  opens them in the Rerun viewer. Without rerun-sdk it still prints the summary.

Also `c5t-trace from-result RESULT.json --rrd OUT.rrd`: a recording straight from a pack check's
output (the eCVT re-engage trace with its worst point, or the control check's step responses).

This shows traces; it judges nothing (the packs' checks do). On the practice eCVT trace it marks
the re-engage 0.592 s late at t = 2.092 s. rerun-sdk (MIT/Apache-2.0) is a new install, so
the owner's yes first. 7 tests; the recording was read back with Rerun's own tool.
