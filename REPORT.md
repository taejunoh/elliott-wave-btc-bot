# Carry log report

NO CONCLUSION — single look on 2027-06-11T00:00:00Z

Generated 2026-12-18T00:33:35Z. Window 2026-12-13T00:00:00Z to 2027-06-11T00:00:00Z (180 days, 6 blocks of 720 h); the 48 h before T0 are a shakedown.

## Shakedown acceptance

Logging must start before T0 - 48 h: first record 2026-12-09T22:46:21Z, T0 - 48 h 2026-12-11T00:00:00Z.

- official rate in 47 of 47 expected hours (1 closed hours left out, 0 missing): ok (at most 1 missing)
- logging started before T0 - 48 h: ok
- exactly one funding_time per open hour: ok
- proxy median abs error: 1.24e-06 (ok, limit 2e-06)

Shakedown: ACCEPTED

## Blocks to date

| block | open hours | official | proxy | unfilled | official coverage | mean rate | gross $ per contract |
|---|---|---|---|---|---|---|---|
| 1 | 120 | 120 | 0 | 0 | 100.0% | 0.075 bp/h | 0.41 |
| 2 | 0 | 0 | 0 | 0 | 0.0% | 0.000 bp/h | 0.00 |
| 3 | 0 | 0 | 0 | 0 | 0.0% | 0.000 bp/h | 0.00 |
| 4 | 0 | 0 | 0 | 0 | 0.0% | 0.000 bp/h | 0.00 |
| 5 | 0 | 0 | 0 | 0 | 0.0% | 0.000 bp/h | 0.00 |
| 6 | 0 | 0 | 0 | 0 | 0.0% | 0.000 bp/h | 0.00 |

Proxy: median abs error vs official 1.39e-06 (counts).
Gap hours so far: 0; errors logged: 0.
