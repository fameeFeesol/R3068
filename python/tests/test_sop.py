"""Unit tests: each SOP formula checked against a hand calculation,
plus the Section 9 worked example (17 Dec 2026) for Step 1 and Step 5."""
import math

import numpy as np
import pandas as pd
import pytest

from swsmc.config import SOPConfig
from swsmc.risk import Account, Position, SymbolSpec, account_guard, lot_size
from swsmc.structure import SELL, atr, elliott, market_structure, retracement_pct, zigzag
from swsmc.levels import cluster, Level, trendlines
from swsmc.sop import MarketData, run_sop
from swsmc.report import render

CFG = SOPConfig()
PIP = 0.0001


def path_bars(points, step=6 * PIP, wick=1 * PIP, start="2026-09-01"):
    """Deterministic bars walking linearly through `points`."""
    rows, t = [], pd.Timestamp(start)
    prev = points[0]
    for a, b in zip(points[:-1], points[1:]):
        n = max(1, int(math.ceil(abs(b - a) / step)))
        for k in range(1, n + 1):
            c = a + (b - a) * k / n
            rows.append((t, prev, max(prev, c) + wick, min(prev, c) - wick, c, 1000))
            prev = c
            t += pd.Timedelta(hours=4)
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "tick_volume"])


# --- Section 9 path: prior swings, then i, ii, iii and a wave-iv retrace -----
SOP_PATH = [1.0800, 1.0980, 1.0850, 1.0895, 1.0754, 1.0848, 1.0662, 1.0710]


def test_atr_is_sma_of_true_range():
    df = path_bars([1.0, 1.0060, 1.0000])
    a = atr(df, 14)
    h, l, c = df.high.values, df.low.values, df.close.values
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(df))]
    assert a[13] == pytest.approx(np.mean(tr[:14]))
    assert np.isnan(a[12])


def test_zigzag_finds_the_designed_swings():
    df = path_bars(SOP_PATH)
    sw, pend = zigzag(df, atr(df, 14), 1.5)
    got = [round(s.price, 4) for s in sw]
    # pivots carry the 1-pip wick
    assert got[-6:] == [1.0981, 1.0849, 1.0896, 1.0753, 1.0849, 1.0661]
    assert pend.kind == +1 and pend.pending


def test_structure_bearish_with_choch_at_last_lower_high():
    st = market_structure(path_bars(SOP_PATH), "H4", CFG)
    assert st.trend == SELL
    assert st.choch_level == pytest.approx(1.0849, abs=1e-6)
    assert st.bos_level == pytest.approx(1.0753, abs=1e-6)      # last LL broken by a close


def test_elliott_matches_section9_example():
    st = market_structure(path_bars(SOP_PATH), "H4", CFG)
    ec = elliott(st, SELL)
    assert ec.valid and ec.state.startswith("wave iv")
    p = [x.price for x in ec.points]
    assert p[0] == pytest.approx(1.0896, abs=1e-6) and p[3] == pytest.approx(1.0661, abs=1e-6)
    # SOP formula with the SOP's own numbers: |1.0848-1.0754| / |1.0754-1.0895| = 94/141 = 66.7 %
    assert retracement_pct(1.0895, 1.0754, 1.0848) == pytest.approx(66.67, abs=0.01)
    assert ec.invalidation == pytest.approx(1.0753, abs=1e-6)    # end of wave i
    assert "sharp ii" in ec.alternation
    lo, hi = ec.wave4_zone                                        # 23.6-50 % of iii
    iii = p[2] - p[3]
    assert lo == pytest.approx(p[3] + 0.236 * iii) and hi == pytest.approx(p[3] + 0.5 * iii)


def test_elliott_rule3_violation_invalidates():
    # wave iv rallies above the end of wave i (1.0754) -> invalid
    st = market_structure(path_bars([1.0800, 1.0980, 1.0850, 1.0895, 1.0754, 1.0848, 1.0662, 1.0780]), "H4", CFG)
    ec = elliott(st, SELL)
    assert not ec.valid
    assert not ec.rules["R3 iv outside i territory"][0]


def test_trendline_value_formula():
    df = path_bars(SOP_PATH)
    st = market_structure(df, "H4", CFG)
    tls, _ = trendlines(df, st, CFG)
    res = [t for t in tls if t.kind == "resistance"][0]
    m = (res.p2 - res.p1) / (res.i2 - res.i1)
    n = len(df) - res.i2
    assert res.value_now == pytest.approx(res.p2 + m * n)


def test_cluster_scores_distinct_methods_within_8_pips():
    lv = [Level("Fibonacci", 1.0740, 1.0740, "H4", "a"), Level("Round", 1.0750, 1.0750, "-", "b"),
          Level("Fibonacci", 1.0745, 1.0745, "D1", "c"), Level("SnD", 1.0733, 1.0753, "H4", "d"),
          Level("Round", 1.0800, 1.0800, "-", "e")]
    zones, res, sup = cluster(lv, 1.0710, CFG)
    z = res[0]
    assert (z.lo, z.hi) == (1.0733, 1.0753)
    assert z.score == 3                    # Fibonacci counted once
    assert res[1].score == 1 and res[1].name == "R2"


def test_lot_size_section9():
    # Equity 106.39 x 2 % / (39 pips x $0.10) = 2.1278 / 3.9 = 0.5456 -> round DOWN -> 0.54
    spec = SymbolSpec()
    ls = lot_size(106.39, 39.0, spec, CFG)
    assert ls.pip_value == pytest.approx(0.10)
    assert ls.raw == pytest.approx(0.54558, abs=1e-5)
    assert ls.lots == pytest.approx(0.54)


def test_guard_blocks_section9():
    spec = SymbolSpec(leverage=1000)
    acc = Account(equity=106.39, balance=106.39 + 5.3, margin=spec.margin(20, 1.06942), stopout_level=20)
    pos = [Position(1, -1, 20.0, 1.06942, 0.0, 0.0, spec.name)]          # 20-lot short, no SL
    g = account_guard(acc, spec, pos, [], SELL, 1.0743, 1.0782, 0.54, 1.0710, CFG)
    assert not g.passed
    # existing short: -(1.0782-1.0710)/0.00001 x 0.01 x 20 = -720 x 0.2 = -144.00
    assert g.lines[0].pnl_change == pytest.approx(-144.0)
    assert any("no stop loss" in r for r in g.reasons)
    assert g.projected_equity < 0
    # stop-out of the existing book lands below the Plan A stop
    assert 1.0750 < g.stopout_price < 1.0782


def test_guard_passes_clean_account():
    spec = SymbolSpec(leverage=1000)
    acc = Account(equity=1000.0, balance=1000.0, margin=0.0, stopout_level=20)
    g = account_guard(acc, spec, [], [], SELL, 1.0743, 1.0782, 5.12, 1.0710, CFG)
    assert g.passed
    assert g.lines[-1].pnl_change == pytest.approx(-390 * 0.01 * 5.12)


def synthetic_md(seed=7):
    rng = np.random.default_rng(seed)
    n = 60 * 24 * 12 * 5 // 5          # ~5 months of M5
    drift = -0.0000012
    ret = rng.normal(drift, 0.00025, n)
    close = 1.10 + np.cumsum(ret)
    t = pd.date_range("2026-07-01", periods=n, freq="5min")
    op = np.r_[close[0], close[:-1]]
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0001, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0001, n))
    m5 = pd.DataFrame(dict(time=t, open=op, high=hi, low=lo, close=close, tick_volume=rng.integers(50, 400, n)))
    from swsmc.feeds.dukascopy import resample
    bars = {tf: resample(m5, tf) for tf in ("W1", "D1", "H4", "H1", "M15")}
    bars["M5"] = m5
    last = close[-1]
    return MarketData(bars, last - 0.00008, last + 0.00008, t[-1])


@pytest.mark.parametrize("seed", [1, 7, 21, 99])
def test_full_pipeline_runs_and_reports(seed):
    md = synthetic_md(seed)
    acc = Account(equity=500.0, balance=500.0, margin=0.0)
    r = run_sop(md, CFG, acc, SymbolSpec())
    txt = render(r)
    assert "VERDICT" in txt and set(r.steps) == {"1", "2", "3", "4", "5"}
    assert 0 <= r.score.seller_pct <= 100
    assert r.score.seller_pct + r.score.buyer_pct == pytest.approx(100)


def test_dealing_range_extends_to_running_extreme():
    from swsmc.momentum import dealing_range
    # last confirmed swings H 1.0849 / L 1.0661, then a new leg down to 1.0600 still pending
    df = path_bars(SOP_PATH[:-1] + [1.0710, 1.0600])
    st = market_structure(df, "H4", CFG)
    assert st.pending.kind == -1 and st.pending.price < 1.0661
    dr = dealing_range(st)
    assert dr.lo == pytest.approx(st.pending.price)
    assert dr.position_pct(1.0650) > 0          # price is measured inside the live range


def test_plan_b_requires_a_higher_low():
    from swsmc.entry import plan_b
    from swsmc.structure import Structure
    from swsmc.structure import ElliottCount
    h1 = path_bars([1.0700, 1.0650, 1.0690, 1.0640, 1.0660, 1.0630], step=3 * PIP)   # lower lows only
    st = market_structure(h1, "H1", CFG)
    p = plan_b(SELL, 1.0632, h1, st, st, [], [], ElliottCount(), [], [], [], None, 1.0, CFG, None)
    assert not p.available
    assert not p.conditions["1 H1 close through structure"][0]
