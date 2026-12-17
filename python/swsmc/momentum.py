"""Step 3 - Momentum and who is in control (3A-3F), incl. the SMC toolkit."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import pandas as pd

from .config import SOPConfig
from .levels import Zone
from .structure import BUY, NONE, SELL, Structure, avg_body, avg_volume

SIDE = {SELL: "seller", BUY: "buyer", NONE: "neutral"}


@dataclass
class Vote:
    factor: str
    tf: str
    weight: int
    side: int
    detail: str


# ----------------------------------------------------------------------------
# 3A Big candles
# ----------------------------------------------------------------------------
@dataclass
class BigCandles:
    tf: str
    bars: int
    seller_pips: float
    buyer_pips: float
    count_sell: int
    count_buy: int
    traps: List[int]
    big_idx: List[int]

    @property
    def ratio(self) -> float:
        return self.seller_pips / self.buyer_pips if self.buyer_pips > 0 else float("inf")


def big_candles(df: pd.DataFrame, cfg: SOPConfig, tf: str, bars: int, bias: int) -> BigCandles:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    ab = avg_body(df, cfg.avg_body_period)
    n = len(df)
    s_p = b_p = 0.0
    cs = cb = 0
    traps, big = [], []
    for i in range(max(0, n - bars), n):
        body = abs(c[i] - o[i])
        if np.isnan(ab[i]) or body < cfg.big_body_mult * ab[i]:
            continue
        big.append(i)
        if c[i] < o[i]:
            s_p += cfg.pips(body); cs += 1
            if bias == BUY and i + 1 < n and h[i + 1:].max() > o[i]:
                traps.append(i)              # bear trap: big red candle fully retraced
        else:
            b_p += cfg.pips(body); cb += 1
            if bias == SELL and i + 1 < n and l[i + 1:].min() < o[i]:
                traps.append(i)              # bull trap: big green candle fully retraced
    return BigCandles(tf, bars, s_p, b_p, cs, cb, traps, big)


# ----------------------------------------------------------------------------
# 3B Leg speed
# ----------------------------------------------------------------------------
@dataclass
class LegSpeed:
    tf: str
    impulse_pips: float = 0
    impulse_bars: int = 0
    impulse_dir: int = NONE
    counter_pips: float = 0
    counter_bars: int = 0
    counter_dir: int = NONE
    retrace_pct: float = float("nan")

    @property
    def impulse_speed(self):
        return self.impulse_pips / max(self.impulse_bars, 1)

    @property
    def counter_speed(self):
        return self.counter_pips / max(self.counter_bars, 1)

    @property
    def corrective(self):
        return self.counter_speed < self.impulse_speed


def leg_speed(df: pd.DataFrame, st: Structure, cfg: SOPConfig, tf: str) -> LegSpeed:
    ls = LegSpeed(tf)
    sw = st.swings
    if len(sw) < 2:
        return ls
    a, b = sw[-2], sw[-1]
    ls.impulse_pips = cfg.pips(abs(b.price - a.price))
    ls.impulse_bars = b.idx - a.idx
    ls.impulse_dir = BUY if b.price > a.price else SELL
    if st.pending is not None:
        end_p, end_i = st.pending.price, st.pending.idx
    else:
        end_p, end_i = df["close"].iat[-1], len(df) - 1
    ls.counter_pips = cfg.pips(abs(end_p - b.price))
    ls.counter_bars = max(end_i - b.idx, 1)
    ls.counter_dir = BUY if end_p > b.price else SELL
    ls.retrace_pct = ls.counter_pips / ls.impulse_pips * 100 if ls.impulse_pips else float("nan")
    return ls


# ----------------------------------------------------------------------------
# 3C Sideways ranges (+ upthrust / spring for 3D)
# ----------------------------------------------------------------------------
@dataclass
class Box:
    tf: str
    start: int
    end: int
    lo: float
    hi: float
    breakout_dir: int = NONE
    breakout_idx: Optional[int] = None
    upthrust_idx: Optional[int] = None
    spring_idx: Optional[int] = None


def sideways(df: pd.DataFrame, atr_arr: np.ndarray, cfg: SOPConfig, tf: str, min_bars: int,
             lookback: int = 120) -> Optional[Box]:
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    n = len(df)
    boxes = []
    i = max(0, n - lookback)
    while i < n:
        if np.isnan(atr_arr[i]):
            i += 1
            continue
        lo, hi, j = l[i], h[i], i
        while j + 1 < n and max(hi, h[j + 1]) - min(lo, l[j + 1]) <= cfg.range_atr_mult * atr_arr[j + 1]:
            j += 1
            lo, hi = min(lo, l[j]), max(hi, h[j])
        if j - i + 1 >= min_bars:
            boxes.append(Box(tf, i, j, lo, hi))
            i = j + 1
        else:
            i += 1
    if not boxes:
        return None
    bx = boxes[-1]
    for k in range(bx.end + 1, n):
        a = atr_arr[k]
        if c[k] > bx.hi + cfg.breakout_atr_mult * a:
            bx.breakout_dir, bx.breakout_idx = BUY, k
            break
        if c[k] < bx.lo - cfg.breakout_atr_mult * a:
            bx.breakout_dir, bx.breakout_idx = SELL, k
            break
        if h[k] > bx.hi and c[k] <= bx.hi:
            bx.upthrust_idx = k
        if l[k] < bx.lo and c[k] >= bx.lo:
            bx.spring_idx = k
    return bx


# ----------------------------------------------------------------------------
# 3D Wyckoff (tick volume)
# ----------------------------------------------------------------------------
@dataclass
class Wyckoff:
    tf: str
    events: List[tuple] = field(default_factory=list)  # (idx, name, side, text)

    @property
    def side(self) -> int:
        s = sum(e[2] for e in self.events)
        return int(np.sign(s))


def wyckoff(df: pd.DataFrame, st: Structure, cfg: SOPConfig, tf: str, bars: int,
            key_res: List[Zone], key_sup: List[Zone], box: Optional[Box]) -> Wyckoff:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    v = df["tick_volume"].to_numpy().astype(float)
    av, ab, a = avg_volume(df), avg_body(df, cfg.avg_body_period), st.atr
    n = len(df)
    w = Wyckoff(tf)
    lo_i = max(2, n - bars)
    ext = {s.idx: s.kind for s in st.swings}
    if st.pending is not None:
        ext[st.pending.idx] = st.pending.kind
    # climax
    for k in range(lo_i, n):
        if np.isnan(av[k]) or np.isnan(a[k]):
            continue
        if v[k] >= cfg.climax_vol_mult * av[k] and (h[k] - l[k]) >= cfg.climax_range_atr * a[k]:
            kind = next((ext[j] for j in (k - 1, k, k + 1) if j in ext), None)
            if kind == +1:
                w.events.append((k, "buying climax", SELL, f"vol {v[k]:.0f} = {v[k]/av[k]:.1f}x avg at high"))
            elif kind == -1:
                w.events.append((k, "selling climax", BUY, f"vol {v[k]:.0f} = {v[k]/av[k]:.1f}x avg at low"))
    # exhaustion: new extreme on 3 bars of falling volume
    for e_i, kind in ext.items():
        if e_i < lo_i or e_i < 2:
            continue
        falling = v[e_i - 2] > v[e_i - 1] > v[e_i]
        if kind == -1 and falling and l[e_i - 1] < l[e_i - 2] and l[e_i] < l[e_i - 1]:
            w.events.append((e_i, "exhaustion (no supply)", BUY, "3 lower lows on falling volume"))
        if kind == +1 and falling and h[e_i - 1] > h[e_i - 2] and h[e_i] > h[e_i - 1]:
            w.events.append((e_i, "exhaustion (no demand)", SELL, "3 higher highs on falling volume"))
    # absorption inside a key zone
    for k in range(lo_i, n):
        if np.isnan(av[k]) or np.isnan(ab[k]):
            continue
        if v[k] >= cfg.absorb_vol_mult * av[k] and abs(c[k] - o[k]) <= cfg.absorb_body_mult * ab[k]:
            for z in key_res:
                if h[k] >= z.lo and l[k] <= z.hi:
                    w.events.append((k, "absorption at resistance", SELL, f"{z.name} {z.lo:.5f}-{z.hi:.5f}"))
                    break
            else:
                for z in key_sup:
                    if h[k] >= z.lo and l[k] <= z.hi:
                        w.events.append((k, "absorption at support", BUY, f"{z.name} {z.lo:.5f}-{z.hi:.5f}"))
                        break
    # upthrust / spring of the latest range box
    if box is not None and box.upthrust_idx is not None and box.breakout_dir != BUY:
        w.events.append((box.upthrust_idx, "upthrust", SELL, f"false break above {box.hi:.5f}"))
    if box is not None and box.spring_idx is not None and box.breakout_dir != SELL:
        w.events.append((box.spring_idx, "spring", BUY, f"false break below {box.lo:.5f}"))
    w.events.sort(key=lambda e: e[0])
    return w


# ----------------------------------------------------------------------------
# 3E Smart money concepts
# ----------------------------------------------------------------------------
@dataclass
class OrderBlock:
    tf: str
    idx: int
    direction: int       # SELL = bearish OB (last up candle before the down impulse)
    lo: float
    hi: float
    mitigated: bool
    invalid: bool

    @property
    def distal(self):
        return self.hi if self.direction == SELL else self.lo


def order_block(df: pd.DataFrame, st: Structure, tf: str) -> Optional[OrderBlock]:
    if st.bos_idx is None or st.bos_dir == NONE:
        return None
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    d = st.bos_dir
    j = st.bos_idx
    while j > 0 and np.sign(c[j] - o[j]) == d:     # walk back through the displacement run
        j -= 1
    if np.sign(c[j] - o[j]) != -d:
        return None
    ob = OrderBlock(tf, j, d, l[j], h[j], False, False)
    after = slice(st.bos_idx + 1, len(df))
    if d == SELL:
        ob.mitigated = bool(np.any(h[after] >= l[j]))
        ob.invalid = bool(np.any(c[after] > h[j]))
    else:
        ob.mitigated = bool(np.any(l[after] <= h[j]))
        ob.invalid = bool(np.any(c[after] < l[j]))
    return ob


@dataclass
class FVG:
    tf: str
    idx: int             # third candle
    direction: int       # SELL = bearish gap
    lo: float
    hi: float
    filled: bool


def fvgs(df: pd.DataFrame, tf: str, lookback: int = 150) -> List[FVG]:
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    n = len(df)
    out = []
    for i in range(max(2, n - lookback), n):
        if l[i - 2] > h[i]:                       # bearish: candle-1 low above candle-3 high
            g = FVG(tf, i, SELL, h[i], l[i - 2], False)
            g.filled = bool(np.any(h[i + 1:] >= g.hi))
            out.append(g)
        elif h[i - 2] < l[i]:                     # bullish
            g = FVG(tf, i, BUY, h[i - 2], l[i], False)
            g.filled = bool(np.any(l[i + 1:] <= g.lo))
            out.append(g)
    return out


@dataclass
class Liquidity:
    kind: str            # "BSL" (equal highs) | "SSL" (equal lows) | "prior H1 high/low"
    tf: str
    price: float
    idx: int             # bar of the newer pivot
    swept: bool
    sweep_idx: Optional[int] = None


def liquidity(df: pd.DataFrame, st: Structure, cfg: SOPConfig, tf: str) -> List[Liquidity]:
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    tol = cfg.liquidity_pips * cfg.pip
    out = []
    for kind, k, arr in (("BSL", +1, h), ("SSL", -1, l)):
        pts = [s for s in st.swings if s.kind == k]
        for a_i in range(len(pts)):
            for b_i in range(a_i + 1, min(a_i + 4, len(pts))):
                a, b = pts[a_i], pts[b_i]
                if abs(a.price - b.price) <= tol:
                    lvl = max(a.price, b.price) if k == +1 else min(a.price, b.price)
                    after = arr[b.idx + 1:]
                    hit = np.where(after > lvl)[0] if k == +1 else np.where(after < lvl)[0]
                    sw = len(hit) > 0
                    if any(q.kind == kind and abs(q.price - lvl) < 1e-9 for q in out):
                        continue
                    out.append(Liquidity(kind, tf, lvl, b.idx, sw, b.idx + 1 + int(hit[0]) if sw else None))
    return out


@dataclass
class DealingRange:
    hi: float
    lo: float
    hi_idx: int
    lo_idx: int

    @property
    def eq(self):
        return (self.hi + self.lo) / 2

    def ote(self, bias: int, a: float, b: float):
        r = self.hi - self.lo
        if bias == SELL:
            return self.lo + a * r, self.lo + b * r
        return self.hi - b * r, self.hi - a * r

    def position_pct(self, price: float) -> float:
        """0 % = range low, 100 % = range high."""
        return (price - self.lo) / (self.hi - self.lo) * 100


def dealing_range(st: Structure) -> Optional[DealingRange]:
    """Last H4 swing high to swing low. If the leg in progress has already run
    beyond one end, that end moves to the running (pending) extreme."""
    hs = [s for s in st.swings if s.kind == +1]
    ls = [s for s in st.swings if s.kind == -1]
    if not hs or not ls:
        return None
    dr = DealingRange(hs[-1].price, ls[-1].price, hs[-1].idx, ls[-1].idx)
    p = st.pending
    if p is not None and p.kind == -1 and p.price < dr.lo:
        dr.lo, dr.lo_idx = p.price, p.idx
    if p is not None and p.kind == +1 and p.price > dr.hi:
        dr.hi, dr.hi_idx = p.price, p.idx
    return dr


# ----------------------------------------------------------------------------
# 3F Weighted scorecard
# ----------------------------------------------------------------------------
@dataclass
class Scorecard:
    votes: List[Vote]

    @property
    def seller_pts(self):
        return sum(v.weight for v in self.votes if v.side == SELL)

    @property
    def buyer_pts(self):
        return sum(v.weight for v in self.votes if v.side == BUY)

    @property
    def seller_pct(self):
        t = self.seller_pts + self.buyer_pts
        return self.seller_pts / t * 100 if t else 50.0

    @property
    def buyer_pct(self):
        return 100.0 - self.seller_pct if (self.seller_pts + self.buyer_pts) else 50.0


def _cmp(a: float, b: float) -> int:
    return SELL if a > b else BUY if b > a else NONE
