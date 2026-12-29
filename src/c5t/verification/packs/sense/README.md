# c5t sense pack: does it make sense?

The owner's bar for an extrapolated claim (2026-12-25): "it doesn't need to get 100% of the time,
but it needs to at least make sense". Three checks, with Pint for units:

| Check | Passes when | The rule it names |
|---|---|---|
| `sense.units` | every term of a sum (and the expected result) has one dimension | every term of a sum has one dimension |
| `sense.balance` | in = out + stored within the tolerance, in one dimension (energy, power, mass) | conservation; more out than in "creates" and fails |
| `sense.limits` | the value is inside its limits: efficiency and probability 0..1, absolute temperature at least 0 K, mass at least 0, speed below light speed, or bounds given with units | the built-in or given limits |

    c5t-sense-check sense.balance --input fixtures/fx_sense/balance.json
    c5t-check sense.limits --input fixtures/fx_sense/limits.json

The plan stage's extrapolated claims name these checks' turns for units, balance and limits
(`stage claim add ... --sense units=N --sense balance=N --sense limits=N`). Without Pint a
check is SKIPPED when the input says `"optional": true`, otherwise FAIL `tool_missing: pint`.
