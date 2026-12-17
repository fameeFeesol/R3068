"""Step 1 - Trend by market structure (1A) and Elliott wave (1B).

Bars are numpy-friendly OHLCV frames, oldest first, CLOSED bars only
(columns: time, open, high, low, close, tick_volume).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import pandas as pd

from .config import SOPConfig

SELL, NONE, BUY = -1, 0, 1


# ----------------------------------------------------------------------------
# Basic series
# ----------------------------------------------------------------------------
def atr(df: pd.DataFrame, period: int = 14) -> np.ndarray:
    """ATR as MT5's iATR computes it: simple average of the true range."""
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    prev_c = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - prev_c), np.abs(l - prev_c)]), axis=0)
    tr[0] = h[0] - l[0]
    out = pd.Series(tr).rolling(period, min_periods=period).mean().to_numpy()
    return out


def avg_body(df: pd.DataFrame, period: int = 20) -> np.ndarray:
    """Average body of the `period` bars BEFORE each bar (the bar itself excluded)."""
    body = (df["close"] - df["open"]).abs()
    return body.rolling(period, min_periods=period).mean().shift(1).to_numpy()


def avg_volume(df: pd.DataFrame, period: int = 20) -> np.ndarray:
    v = df["tick_volume"].astype(float)
    return v.rolling(period, min_periods=period).mean().shift(1).to_numpy()


# ----------------------------------------------------------------------------
# ZigZag swings (Section 2: pivot confirmed after a 1.5 x ATR reversal)
# ----------------------------------------------------------------------------
@dataclass
class Swing:
    idx: int            # bar index of the pivot
    price: float
    kind: int           # +1 swing high, -1 swing low
    confirm_idx: int    # bar on which the 1.5 x ATR reversal confirmed it (-1 = pending)

    @property
    def pending(self) -> bool:
        return self.confirm_idx < 0


def zigzag(df: pd.DataFrame, atr_arr: np.ndarray, mult: float):
    """Return (confirmed swings, pending extreme).

    The pending extreme is the running high (or low) of the leg in progress;
    it becomes a swing only when price reverses mult x ATR from it.
    """
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    swings: List[Swing] = []
    valid = np.where(~np.isnan(atr_arr))[0]
    if len(valid) == 0:
        return swings, None
    s = int(valid[0])
    direction = 0
    hi_i = lo_i = s
    for i in range(s, n):
        a = atr_arr[i] * mult
        if direction == 0:
            if h[i] > h[hi_i]:
                hi_i = i
            if l[i] < l[lo_i]:
                lo_i = i
            if hi_i < i and h[hi_i] - l[i] >= a:
                swings.append(Swing(hi_i, h[hi_i], +1, i))
                direction = -1
                lo_i = hi_i + 1 + int(np.argmin(l[hi_i + 1:i + 1]))
            elif lo_i < i and h[i] - l[lo_i] >= a:
                swings.append(Swing(lo_i, l[lo_i], -1, i))
                direction = +1
                hi_i = lo_i + 1 + int(np.argmax(h[lo_i + 1:i + 1]))
        elif direction == +1:                       # leg up: track the high
            if h[i] > h[hi_i]:
                hi_i = i
            elif h[hi_i] - l[i] >= a:
                swings.append(Swing(hi_i, h[hi_i], +1, i))
                direction = -1
                lo_i = hi_i + 1 + int(np.argmin(l[hi_i + 1:i + 1]))
        else:                                       # leg down: track the low
            if l[i] < l[lo_i]:
                lo_i = i
            elif h[i] - l[lo_i] >= a:
                swings.append(Swing(lo_i, l[lo_i], -1, i))
                direction = +1
                hi_i = lo_i + 1 + int(np.argmax(h[lo_i + 1:i + 1]))
    if direction == +1:
        pending = Swing(hi_i, h[hi_i], +1, -1)
    elif direction == -1:
        pending = Swing(lo_i, l[lo_i], -1, -1)
    else:
        pending = None
    return swings, pending


# ----------------------------------------------------------------------------
# 1A Market structure
# ----------------------------------------------------------------------------
@dataclass
class Structure:
    tf: str
    trend: int = NONE                 # -1 bearish, +1 bullish, 0 range
    label: str = "range"
    swings: List[Swing] = field(default_factory=list)
    pending: Optional[Swing] = None
    last_highs: List[Swing] = field(default_factory=list)
    last_lows: List[Swing] = field(default_factory=list)
    bos_level: Optional[float] = None
    bos_idx: Optional[int] = None     # bar whose close broke the level
    bos_dir: int = NONE
    choch_level: Optional[float] = None
    choch_fired: bool = False
    atr: Optional[np.ndarray] = None
    note: str = ""


def market_structure(df: pd.DataFrame, tf: str, cfg: SOPConfig) -> Structure:
    a = atr(df, cfg.atr_period)
    swings, pending = zigzag(df, a, cfg.swing_atr_mult)
    st = Structure(tf=tf, swings=swings, pending=pending, atr=a)
    highs = [s for s in swings if s.kind == +1]
    lows = [s for s in swings if s.kind == -1]
    c = df["close"].to_numpy()
    # A running leg that has already CLOSED beyond the previous swing (a BOS) has
    # made the newest LL / HH, even though the 1.5 x ATR reversal has not yet
    # confirmed it as a pivot.
    p = pending
    if p is not None and p.kind == -1 and lows and p.price < lows[-1].price \
            and np.any(c[lows[-1].idx + 1:] < lows[-1].price):
        lows = lows + [p]
    if p is not None and p.kind == +1 and highs and p.price > highs[-1].price \
            and np.any(c[highs[-1].idx + 1:] > highs[-1].price):
        highs = highs + [p]
    st.last_highs, st.last_lows = highs[-2:], lows[-2:]
    if len(highs) < 2 or len(lows) < 2:
        st.note = "not enough swings"
        return st
    h1, h2 = highs[-2], highs[-1]
    l1, l2 = lows[-2], lows[-1]
    if h2.price < h1.price and l2.price < l1.price:
        st.trend, st.label = SELL, "bearish (LH + LL)"
        st.choch_level = h2.price                 # last lower high
        after = c[h2.idx + 1:]
        st.choch_fired = bool(np.any(after > h2.price))
    elif h2.price > h1.price and l2.price > l1.price:
        st.trend, st.label = BUY, "bullish (HH + HL)"
        st.choch_level = l2.price                 # last higher low
        after = c[l2.idx + 1:]
        st.choch_fired = bool(np.any(after < l2.price))
    else:
        st.trend, st.label = NONE, "range (mixed swings)"
    if st.choch_fired:
        st.note = f"CHoCH: close beyond {st.choch_level:.5f} - trend disabled"
        st.label = "CHoCH printed -> range"
        st.trend = NONE
    # latest BOS: most recent swing closed beyond (in the trend direction;
    # for a range, whichever side broke last)
    bos_dn, bos_up = _latest_break(lows, c), _latest_break(highs, c)
    if st.trend == SELL:
        pick = bos_dn
    elif st.trend == BUY:
        pick = bos_up
    else:
        cands = [b for b in (bos_dn, bos_up) if b]
        pick = max(cands, key=lambda b: b[1]) if cands else None
    if pick:
        st.bos_level, st.bos_idx, st.bos_dir = pick
    return st


def _latest_break(ref: List[Swing], c: np.ndarray):
    """(level, bar that closed beyond it, direction) for the newest broken swing."""
    for s in reversed(ref):
        after = c[s.idx + 1:]
        hit = np.where(after < s.price)[0] if s.kind == -1 else np.where(after > s.price)[0]
        if len(hit):
            return s.price, s.idx + 1 + int(hit[0]), (SELL if s.kind == -1 else BUY)
    return None


# ----------------------------------------------------------------------------
# 1B Elliott wave
# ----------------------------------------------------------------------------
@dataclass
class ElliottCount:
    valid: bool = False
    state: str = "no count"
    points: List[Swing] = field(default_factory=list)  # P0..Pn (last may be pending)
    lengths: List[float] = field(default_factory=list)  # wave lengths in price
    retrace_ii_pct: float = float("nan")
    rules: dict = field(default_factory=dict)            # rule -> (pass?, text)
    invalidation: Optional[float] = None
    wave4_zone: Optional[tuple] = None                   # (lo, hi)
    wave5_targets: List[float] = field(default_factory=list)
    v_cap: Optional[float] = None
    alternation: str = ""
    higher_degree_ext: dict = field(default_factory=dict)


def _check_count(pts: List[Swing], d: int):
    """Test pts = P0..Pk as an impulse in direction d (-1 down / +1 up)."""
    L = [abs(pts[i + 1].price - pts[i].price) for i in range(len(pts) - 1)]
    m = len(pts)
    rules = {}
    # R0: wave iii must travel beyond the end of wave i
    r0 = (pts[3].price - pts[1].price) * d > 0
    rules["R0 iii beyond end of i"] = (r0, f"P3 {pts[3].price:.5f} vs P1 {pts[1].price:.5f}")
    # R1: wave ii retraces < 100 % of wave i
    ret = L[1] / L[0] * 100 if L[0] > 0 else 999
    rules["R1 ii < 100% of i"] = (ret < 100, f"ii = {ret:.1f}% of i")
    # R2: wave iii is not the shortest of i, iii, v
    v_cap = None
    if m >= 7:                                  # v complete
        ok2 = L[2] > min(L[0], L[4])
        txt = f"i={L[0]:.5f} iii={L[2]:.5f} v={L[4]:.5f}"
    elif m == 6:                                # v running (P5 pending)
        if L[2] >= L[0]:
            ok2, txt = True, f"iii {L[2]:.5f} >= i {L[0]:.5f}"
        else:
            v_cap = pts[4].price + d * L[2]
            ok2 = L[4] < L[2]
            txt = f"iii < i, so v must stay shorter than iii (cap {v_cap:.5f}); v so far {L[4]:.5f}"
    else:
        if L[2] >= L[0]:
            ok2, txt = True, f"iii {L[2]:.5f} >= i {L[0]:.5f}"
        else:
            ok2 = True
            txt = f"iii {L[2]:.5f} < i {L[0]:.5f}: conditional, v must be < iii"
    rules["R2 iii not shortest"] = (ok2, txt)
    # R3: wave iv does not enter wave i territory
    if m >= 5:
        ok3 = (pts[4].price - pts[1].price) * d > 0
        rules["R3 iv outside i territory"] = (ok3, f"P4 {pts[4].price:.5f} vs end of i P1 {pts[1].price:.5f}")
    else:
        rules["R3 iv outside i territory"] = (True, "wave iv not started")
    return all(v[0] for v in rules.values()), rules, L, ret, v_cap


def elliott(st: Structure, bias: int, higher: Optional[Structure] = None) -> ElliottCount:
    """Fit P0..P5 on the last swings (the pending extreme is the last point)."""
    out = ElliottCount()
    if bias == NONE:
        out.state = "no bias - Elliott not applied"
        return out
    pts_all = list(st.swings) + ([st.pending] if st.pending else [])
    start_kind = +1 if bias == SELL else -1       # a down impulse starts at a high
    d = bias
    names = {4: "wave iii in progress", 5: "wave iv in progress (retracing from P3)",
             6: "wave v in progress", 7: "5 waves complete - corrective phase"}
    for m in (5, 6, 4, 7):
        k = len(pts_all) - m
        if k < 0 or pts_all[k].kind != start_kind:
            continue
        pts = pts_all[k:]
        ok, rules, L, ret, v_cap = _check_count(pts, d)
        out.points, out.lengths, out.rules, out.retrace_ii_pct = pts, L, rules, ret
        out.state, out.valid, out.v_cap = names[m], ok, v_cap
        P = [p.price for p in pts]
        if m <= 6:
            out.invalidation = P[1]                # iv may not enter wave i territory
        else:
            out.invalidation = P[5]
        out.wave4_zone = tuple(sorted((P[3] + 0.236 * (P[2] - P[3]), P[3] + 0.5 * (P[2] - P[3]))))
        if m >= 5:
            p4 = P[4]
            out.wave5_targets = [p4 + d * L[0], p4 + d * 0.618 * abs(P[3] - P[0])]
        if ret >= 61.8:
            out.alternation = f"sharp ii ({ret:.0f}%) -> expect sideways iv"
        elif ret <= 38.2:
            out.alternation = f"shallow ii ({ret:.0f}%) -> expect sharp iv"
        else:
            out.alternation = f"ii {ret:.0f}% - no strong alternation signal"
        if not ok:
            out.state += " - INVALID"
        break
    # higher-degree extensions of wave 1 from the end of wave 2 (D1 count)
    if higher is not None:
        hc = elliott(higher, bias, None)
        if hc.valid and len(hc.points) >= 3:
            p0, p1, p2 = (p.price for p in hc.points[:3])
            w1 = abs(p1 - p0)
            out.higher_degree_ext = {f"{r:g}": p2 + d * r * w1 for r in (1.618, 2.0, 2.618)}
    return out


def retracement_pct(p0: float, p1: float, p2: float) -> float:
    """SOP 1B formula: |P2 - P1| / |P1 - P0| x 100."""
    return abs(p2 - p1) / abs(p1 - p0) * 100.0
