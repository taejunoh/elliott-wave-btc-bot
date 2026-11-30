"""Strategy G's fixed values (Plan 9 spec 2, 4, 5). None of them is an option of any command.

This file, rules.py and engine.py are frozen once stage 1 has run (spec 3): the stage-1 report records their sha256 and
stages 2 and 3 run only while they are unchanged. So the constants of stages 2 and 3 are here from the start."""

from __future__ import annotations

from ewbot.config import CostParams, RiskProfile
from ewbot.types import H1, H4

# ----------------------------------------------------------------------------- rules (spec 2)
BAR = H4  # the decision bar: UTC 4h bars starting at 00, 04, 08, 12, 16, 20
CANDIDATES = (20, 40, 55, 100)  # N, the entry channel in 4h bars
ATR_BARS = 20
ATR_STOP_MULT = 2.0
RISK = RiskProfile("strategy-g", 0.02, 3.0)  # 2% per trade, leverage at most 3

# ----------------------------------------------------------------------------- costs (spec 2)
# Fee 0.114% a side (measured on 2026-11-06), slippage 0.05% a side, long funding 10% a year. A short pays and receives no
# funding: engine.py charges funding to longs only. No per-contract minimum fee, contract 0.01 BTC (CostParams defaults).
COSTS = CostParams(fee_rate=0.00114, slippage=0.0005, funding_apr_long=0.10)
COST_MULT = 1.5  # stage 3, criterion 5: fee and slippage times 1.5, funding unchanged


def scaled_costs(mult: float) -> CostParams:
    """COSTS with the fee and the slippage times ``mult``; funding unchanged (strategy B's scale_costs rule)."""
    return CostParams(fee_rate=COSTS.fee_rate * mult, slippage=COSTS.slippage * mult, funding_apr_long=COSTS.funding_apr_long)


# ----------------------------------------------------------------------------- capital and loss limit (spec 2)
INITIAL_EQUITY = 10_000.0  # stages 2 and 3
COUNT_EQUITY = 1e60  # stage 1: no order can size to 0 contracts, so the count cannot depend on profit and loss
MAX_DD = 0.30  # stage 3 stops at this drawdown from the peak; also the drawdown bar of stages 2 and 3

# ----------------------------------------------------------------------------- stage 1 (spec 4, 5.1)
START_TS = 1_483_228_800  # 2017-01-01 00:00 UTC
END_TS = 1_704_067_200  # 2024-01-01 00:00 UTC, exclusive
MONTHS = 84  # 2017-01 .. 2023-12
GATE_MEDIAN_ENTRIES = 84  # 1.0 per month over 84 months; also the floor a candidate needs to reach stage 2
MAX_MISSING_HOURS = 300  # of the 61,344 hours of the window

# ----------------------------------------------------------------------------- stage 2 (spec 5.2)
MIN_TRAIN_TRADES = 12  # entries a candidate needs in a 24-month training window
WF_OOS_START = "2019-01-01"  # the first test window; folds() default
WF_OOS_END = "2024-01-01"

# ----------------------------------------------------------------------------- stage 3 (spec 4, 5.3)
HOLDOUT_START = END_TS
REPLAY_ANCHOR = 1_696_118_400  # 2023-10-01 00:00 UTC: channels and ATR are computed from here
SPLIT_TS = 1_789_948_800  # 2026-09-21 00:00 UTC: criterion 6 reads the equity at this instant
WINDOW_END_TS = 1_795_305_600  # 2026-11-22 00:00 UTC: end of the descriptive window that starts at SPLIT_TS
MIN_LAST_BAR_TS = WINDOW_END_TS - H1  # 2026-11-21 23:00 UTC: a lock whose last bar is earlier is refused
HOLDOUT_MAX_MISSING_HOURS = 125


def exit_bars(n: int) -> int:
    """The exit channel: N/2 4h bars, rounded down."""
    return n // 2
