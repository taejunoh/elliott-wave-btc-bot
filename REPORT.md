# Carry log report

NO CONCLUSION — single look on 2027-06-11T00:00:00Z

Generated 2026-12-12T00:38:31Z. Window 2026-12-13T00:00:00Z to 2027-06-11T00:00:00Z (180 days, 6 blocks of 720 h); the 48 h before T0 are a shakedown.

## Shakedown acceptance

Logging must start before T0 - 48 h: first record 2026-12-09T22:46:21Z, T0 - 48 h 2026-12-11T00:00:00Z.

Shakedown in progress: judge these lines after T0.

- official rate in 23 of 48 expected hours (0 closed hours left out, 25 missing): NOT ok (at most 1 missing)
- logging started before T0 - 48 h: ok
- exactly one funding_time per open hour: ok
- proxy median abs error: 1.04e-06 (ok, limit 2e-06)

## Blocks to date

| block | open hours | official | proxy | unfilled | official coverage | mean rate | gross $ per contract |
|---|---|---|---|---|---|---|---|

Proxy: median abs error vs official 1.17e-06 (counts).
Gap hours so far: 0; errors logged: 0.
