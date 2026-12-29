# fx_rc

SYNTHETIC test data made up for the tests (2026-12-23); not real judge output.

`ops/` holds the output of the real commands (memory `c5t-session overview` and
`c5t-session handoffs`, core token totals) run on a throwaway store with made-up tries:
a brake that is on, a WISHLIST and a BREAKER_TRIP handoff, one imported dead end, and token
totals with one call that reported nothing.

`decision/status.json` is the output of `c5t-decisions status M1` after the decisions pack's
SYNTHETIC zeta meeting (`decisions/fixtures/zeta_meeting`) was opened and its envelopes posted.

`diff/change.diff` is the FX-BUG bench's known fixes for BUG-1 and BUG-3, joined into one diff.
