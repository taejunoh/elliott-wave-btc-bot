# ewbot: Elliott Wave BTC bot

`ewbot` trades Bitcoin with a mechanical Elliott Wave strategy. It reads waves on 4-hour bars and times entries on 1-hour breakouts. It goes long and short, using four setups (W3, W5, W5 reversal, end of C), and risks 1% of equity per trade at up to 3x leverage in the research and paper layers. The live layer sizes by stage: SHADOW and CANARY trade 1 contract (a signal whose 1-contract risk exceeds 15% of the account is skipped); FULL (user decision 2026-11-05) risks 10% of equity per trade with a 5x leverage cap, reduced to the most contracts the 70% overnight-margin limit holds (about 3.3x long and 2.7x short; the exchange's margin rates may change), with no contract cap (user decision 2026-11-05); when 10% is less than one contract's risk it enters one contract if that risks at most 20% of the account (user decision 2026-11-18). FULL's real-account loss limits are -20% a day and -30% from the peak (-15% in SHADOW and CANARY).

The project was built in three layers. Each layer has to prove itself before the next one gets real money.

| Layer | What it does | Where it runs | Status |
|---|---|---|---|
| **Research** (Plan 1) | Backtest, walk-forward on 2017–2023, one-shot holdout from 2024-01-01 | Your laptop (`ewbot backtest / compare / walkforward / holdout`) | Done. The holdout was run once and is locked in `holdout.lock`. |
| **Paper trading** (Plan 2) | Every hour, replays the frozen strategy on fresh Coinbase candles and records each decision. Builds the out-of-sample trade count. | GitHub Actions, hourly (Cloudflare cron at :37). Ledger on the orphan `paper` branch. | Running since 2026-10-02 |
| **Live trading** (Plan 3) | Turns the same decisions into Coinbase CFM futures orders (`BIP-20DEC30-CDE`, nano BTC perp, 0.01 BTC per contract) with exchange-side stops | A US-East VPS, in Docker | **SHADOW** since 2026-10-05 (no real orders) |
| **Strategy B** (Plan 4) | A separate 15m strategy on BTC and ETH (1h swing structure, Fibonacci zone with an earlier swing, 15m RSI divergence and breakout). Its own walk-forward, one-shot holdout (`holdout-b.lock`) and paper trading (`paper-b` branch). Never touches A. | Your laptop, then GitHub Actions (`paper-b.yml`) | Ended at walk-forward ([`docs/strategy-b.md`](docs/strategy-b.md)) |
| **A-ETH** (Plan 5a) | Strategy A, frozen (same params, code and costs except the 0.1 ETH contract), on ETH-USD: a pre-registered stage 1 on 2017–2023, a one-shot ETH holdout (`holdout-aeth.lock`) and paper trading (`paper-aeth` branch) with its own 50-trade count. Never touches A. | Your laptop, then GitHub Actions (`paper-aeth.yml`) | Ended (stage 2): stage 1 passed, the ETH holdout failed ([`docs/aeth.md`](docs/aeth.md)) |
| **Strategy C** (Plan 5b) | Strategy B2's rules one timeframe up (4h structure and trend, 1h confirmation) on BTC and ETH. | - | Ended before walk-forward: 0.81 trades/month in 2017–2023, too few for a 50-trade holdout ([spec §11](docs/superpowers/specs/2026-10-08-ewbot-plan5b-strategy-c-design.md)) |
| **Strategy D** (Plan 6) | Strategy A's rules one timeframe down (1h waves, 15m breakout trigger) on BTC. | - | Ended at the pre-registered count check before walk-forward: median 3.18 trades/month in 2017–2023, fallback 3.44, bar 4.0; no performance computed ([spec §8](docs/superpowers/specs/2026-11-04-ewbot-plan6-strategy-d-design.md)). |
| **Strategy E** (Plan 7) | Daily channel-breakout trend following on BTC, without waves, with a −30% drawdown limit. | - | Ended at the pre-registered count check before walk-forward: median 0.435 trades/month in 2017–2023, bar 1.0; no performance computed ([spec §8](docs/superpowers/specs/2026-11-04-ewbot-plan7-strategy-e-design.md)). |
| **Strategy F** (Plan 8) | Strategy A's rules on 5m waves and a 1m breakout trigger on BTC. | - | Ended at walk-forward: out-of-sample −97.24%, Sharpe −4.85, 1,697 trades, all 10 folds negative; 2024+ never read ([spec §8](docs/superpowers/specs/2026-11-04-ewbot-plan8-strategy-f-design.md)). |
| **Strategy G** (Plan 9) | Strategy E's channel-breakout rules on 4h bars instead of daily bars on BTC (N = 20, 40, 55, 100 bars), long and short, with the measured 0.114% fee. | - | Ended at stage 3: stage 1 (count gate) passed on 2026-11-30 with a median of 2.494 entries/month in 2017–2023 (bar 1.0); stage 2 (walk-forward) passed on 2026-11-30 with out-of-sample +401.63%, max drawdown 28.21%, Sharpe 1.13 and Calmar 1.35 over 203 trades in 2019–2023, against buy-and-hold +1041.68%, 77.22%, 1.05 and 0.81; final N = 100; stage 3 (lock and one-shot 2024+ holdout) FAILED on 2026-11-30: on 2024-01-01 to 2026-11-30 the strategy returned +3.32% with max drawdown 30.27% (bar 30%), Sharpe 0.15 and Calmar 0.04 against buy-and-hold +38.33%, 0.47 and 0.21; it hit its 30% loss limit on 2025-04-21 and traded no more; strategy G is ended ([spec §9](docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md)). |

## Live stages

| Stage | Orders | How it advances |
|---|---|---|
| **SHADOW** | None. Decisions are checked against paper trading, and orders are only previewed. | Every gate met (no minimum days and no signal since 2026-11-05: decisions and previews must only not disagree, every hourly cycle on time, a clean restart), a trade key, then your explicit `ewbot live stage canary --confirm` |
| **CANARY** | 1 contract | One passed `ewbot live test-trade --confirm` (or ≥ 3 strategy trades or 90 days), with no incident |
| **FULL** | Sized by the strategy: min(10% risk, 5x, 70% overnight margin), no contract cap; a signal the 10% risk sizes to 0 contracts is skipped (the one-contract floor of 2026-11-18 was retired on 2026-12-09) | CANARY passed and paper criteria 1, 2 and 4 met (no 50-trade requirement since 2026-11-05), plus your explicit approval |

Any serious incident pauses trading or demotes the bot, and the Telegram commands `/status`, `/pause`, `/resume` and `/flatten` always work.

Strategy A's live results are judged by a rule registered on 2026-11-18, before the first trade of the live period closed: counted in the engine's R over every signal since FULL began, a cumulative −5R, or no gain after 24 trades or 24 months, pauses new entries, and `/resume` is refused until the rule's way back is met (+4R within 16 trades). `ewbot live status` shows the rule's numbers; details in [docs/live-trading.md](docs/live-trading.md).

## Main commands

```bash
uv run ewbot paper status                    # paper ledger and the go-live criteria (read-only)
ewbot live status                            # on the VPS: stage, position, gates (read-only)
ewbot live stage shadow|canary|full --confirm  # change stage (promotions need every gate)
ewbot live test-trade --confirm              # CANARY: one real 1-contract round trip, run by the running runtime
ewbot live rebase --confirm                  # after a deliberate deposit or withdrawal
bash deploy/live/deploy.sh <tag>             # deploy a tag on origin/master to the VPS
```

On the VPS, run `ewbot live …` inside the container: `docker compose -f deploy/live/docker-compose.yml exec live ewbot live status`.

Tests:

```bash
uv run --group live pytest
```

## Rules that must not be broken

- **Never edit a strategy file.** That covers `types.py`, `config.py`, `indicators.py`, `data/candles.py`, `waves/`, `strategy/`, `engine/`, `execution/` and `risk/`. Any change alters the strategy fingerprint (`e0435223…`), which resets the 50-trade count for good.
- **Never re-run or tune the holdout,** and never edit `holdout.lock`. The same holds for strategy B's `holdout-b.lock`.
- **Strategy B never touches A:** its code stays in `src/ewbot/stratb/` and `src/ewbot/paperb/`, and any change in `stratb/` restarts B's paper count (B fingerprint), never A's.
- **A-ETH never touches A:** its code stays in `src/ewbot/aeth/`; stage 1 and the ETH holdout run once each, and ETH trades are never pooled into A-BTC's 50. Never run `ewbot fetch --product ETH-USD` (it would download 2024+ ETH bars into A-ETH's cache).
- **The live Coinbase account belongs to the bot alone.** Never place a manual BIP order or hold a manual BIP position in it. Never deposit, withdraw, buy spot or set up recurring buys while the bot runs; use `ewbot live rebase --confirm` after a deliberate capital change.
- **Secrets live only on the VPS** (`/etc/ewbot/`, mode 600) **and in GitHub secrets.** Never put them in the repository.
- **A code change no longer restarts SHADOW** (user decision 2026-11-05; it was an operating rule, never code). Strategy files stay frozen all the same.

## Documents

- Operations:
  - [`docs/live-trading.md`](docs/live-trading.md): live-trading runbook. Setup, deploy, backups and restore, emergencies, stage changes.
  - [`docs/paper-trading.md`](docs/paper-trading.md): paper-trading runtime.
  - [`docs/backtest-runtime.md`](docs/backtest-runtime.md): backtest runtime.
  - [`docs/strategy-b.md`](docs/strategy-b.md): strategy B research, holdout and paper trading.
  - [`docs/aeth.md`](docs/aeth.md): A-ETH stage 1, ETH holdout and paper trading.
  - [`docs/carry.md`](docs/carry.md): funding-carry logger (BIP-20DEC30-CDE hourly funding, 180 days, one frozen rule).
- Design specs (`docs/superpowers/specs/`):
  - [Plan 1: research](docs/superpowers/specs/2026-10-01-elliott-wave-btc-bot-design.md)
  - [Plan 2: paper trading](docs/superpowers/specs/2026-10-02-ewbot-plan2-paper-trading-design.md)
  - [Plan 3: live trading](docs/superpowers/specs/2026-10-03-ewbot-plan3-live-trading-design.md)
  - [Plan 4: strategy B](docs/superpowers/specs/2026-10-07-ewbot-plan4-strategy-b-design.md)
  - [Plan 5a: A-ETH](docs/superpowers/specs/2026-10-07-ewbot-plan5a-aeth-design.md)
  - [Plan 5b: strategy C](docs/superpowers/specs/2026-10-08-ewbot-plan5b-strategy-c-design.md) (ended)
  - [Plan 6: strategy D](docs/superpowers/specs/2026-11-04-ewbot-plan6-strategy-d-design.md) (ended)
  - [Plan 7: strategy E](docs/superpowers/specs/2026-11-04-ewbot-plan7-strategy-e-design.md) (ended)
  - [Plan 8: strategy F](docs/superpowers/specs/2026-11-04-ewbot-plan8-strategy-f-design.md) (ended)
  - [Plan 9: strategy G](docs/superpowers/specs/2026-11-30-ewbot-plan9-strategy-g-design.md) (ended)
- Implementation plans: `docs/superpowers/plans/`.

## Layout

```
src/ewbot/            strategy (fingerprinted), backtest, data, cli.py
src/ewbot/paper/      paper-trading runtime (Plan 2)
src/ewbot/live/       live runtime (Plan 3): exchange adapter, reconcile, executor, watchdog, Telegram, stages
src/ewbot/stratb/     strategy B (Plan 4): BTC and ETH 15m data, rules, portfolio engine, walk-forward, holdout (B fingerprint)
src/ewbot/paperb/     strategy B paper trading (Plan 4): runner, ledger adapters, paper-b git sync
src/ewbot/aeth/       A-ETH (Plan 5a): strategy A on ETH - data guard, stage 1, ETH holdout, paper-aeth runtime and sync
src/ewbot/carry/      funding-carry logger: hourly funding log, proxy, frozen rule, evaluator (stdlib only)
deploy/live/          Dockerfile, compose service, deploy.sh, backup.sh and its systemd timer
tests/                research, paper/ and live/ suites
holdout.lock          the one-shot holdout result and its frozen parameters
```
