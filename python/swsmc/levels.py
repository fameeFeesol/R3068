"""Step 2 - Support and resistance by confluence (2A collect, 2B trendline, 2C cluster/score)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import pandas as pd

from .config import SOPConfig
from .structure import BUY, NONE, SELL, ElliottCount, Structure

METHODS = ("SnD", "SBR", "Trendline", "Fibonacci", "Elliott", "Round")


@dataclass
class Level:
    method: str
    lo: float
    hi: float
    tf: str
    label: str


@dataclass
class SnDZone:
    kind: str            # "supply" | "demand"
    pattern: str         # RBD / DBD / DBR / RBR
    tf: str
    start_idx: int
    end_idx: int
    proximal: float
    distal: float
    status: str          # fresh / tested / broken
    touches: int

    @property
    def lo(self):
        return min(self.proximal, self.distal)

    @property
    def hi(self):
        return max(self.proximal, self.distal)


@dataclass
class TrendLine:
    kind: str            # "resistance" | "support"
    i1: int
    p1: float
    i2: int
    p2: float
    slope: float         # price per bar
    value_now: float
    touches: int
    strong: bool
    broken: bool

    def at(self, idx: float) -> float:
        return self.p2 + self.slope * (idx - self.i2)


@dataclass
class Zone:
    lo: float
    hi: float
    items: List[Level] = field(default_factory=list)
    name: str = ""

    @property
    def methods(self):
        return sorted({it.method for it in self.items})

    @property
    def score(self) -> int:
        return len(self.methods)

    @property
    def mid(self) -> float:
        return (self.lo + self.hi) / 2


@dataclass
class LevelsResult:
    snd: List[SnDZone]
    trendlines: List[TrendLine]
    levels: List[Level]
    zones: List[Zone]
    resistance: List[Zone]
    support: List[Zone]
    wedge: bool = False


# ----------------------------------------------------------------------------
# Supply and demand
# ----------------------------------------------------------------------------
def supply_demand(df: pd.DataFrame, atr_arr: np.ndarray, cfg: SOPConfig, tf: str,
                  lookback: int = 300) -> List[SnDZone]:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    n = len(df)
    body, rng = np.abs(c - o), h - l
    is_base = (rng > 0) & (body <= cfg.base_body_ratio * rng)
    out: List[SnDZone] = []
    i = max(1, n - lookback)
    while i < n - 1:
        if not is_base[i] or np.isnan(atr_arr[i]):
            i += 1
            continue
        j = i
        while j + 1 < n and is_base[j + 1] and (j + 1 - i + 1) <= cfg.base_max_candles:
            j += 1
        if j + 1 >= n:
            break
        e = min(n - 1, j + cfg.impulse_bars)
        base_hi, base_lo = h[i:j + 1].max(), l[i:j + 1].min()
        a = atr_arr[j]
        drop = base_lo - l[j + 1:e + 1].min()
        rally = h[j + 1:e + 1].max() - base_hi
        kind = None
        if drop >= cfg.impulse_atr_mult * a and drop >= rally:
            kind = "supply"
        elif rally >= cfg.impulse_atr_mult * a:
            kind = "demand"
        if kind is None:
            i += 1
            continue
        leg_in = "R" if c[i - 1] > o[i - 1] else "D"
        pattern = leg_in + "B" + ("D" if kind == "supply" else "R")
        if kind == "supply":
            proximal = float(np.minimum(o[i:j + 1], c[i:j + 1]).min())
            distal = float(base_hi)
        else:
            proximal = float(np.maximum(o[i:j + 1], c[i:j + 1]).max())
            distal = float(base_lo)
        status, touches, inside = "fresh", 0, True
        for k in range(e + 1, n):
            if (kind == "supply" and c[k] > distal) or (kind == "demand" and c[k] < distal):
                status = "broken"
                break
            now_in = h[k] >= proximal if kind == "supply" else l[k] <= proximal
            if now_in and not inside:
                touches += 1
            inside = now_in
        if status != "broken" and touches:
            status = "tested"
        out.append(SnDZone(kind, pattern, tf, i, j, proximal, distal, status, touches))
        i = j + 1
    return out


# ----------------------------------------------------------------------------
# Support becomes resistance (and the reverse)
# ----------------------------------------------------------------------------
def sbr_levels(df: pd.DataFrame, st: Structure, tf: str, lookback: int = 300) -> List[Level]:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    n = len(df)
    out = []
    for s in st.swings:
        if s.idx < n - lookback:
            continue
        after = c[s.idx + 1:]
        if s.kind == -1:                                  # swing low broken -> resistance
            br = np.where(after < s.price)[0]
            if not len(br):
                continue
            k = s.idx + 1 + int(br[0])
            if np.any(c[k + 1:] > s.price):                 # reclaimed -> no longer valid
                continue
            wick_top = min(o[s.idx], c[s.idx])
            out.append(Level("SBR", s.price, wick_top, tf, f"{tf} SBR (old low {s.price:.5f})"))
        else:                                             # swing high broken -> support
            br = np.where(after > s.price)[0]
            if not len(br):
                continue
            k = s.idx + 1 + int(br[0])
            if np.any(c[k + 1:] < s.price):
                continue
            wick_bot = max(o[s.idx], c[s.idx])
            out.append(Level("SBR", wick_bot, s.price, tf, f"{tf} RBS (old high {s.price:.5f})"))
    return out


# ----------------------------------------------------------------------------
# 2B Trendlines:  TL_now = P_touch2 + m * n,  m = (P2 - P1) / bars between
# ----------------------------------------------------------------------------
def trendlines(df: pd.DataFrame, st: Structure, cfg: SOPConfig):
    c = df["close"].to_numpy()
    n_now = len(df)                         # index of the forming bar
    res = []
    for kind, k in (("resistance", +1), ("support", -1)):
        pts = [s for s in st.swings if s.kind == k]
        if len(pts) < 2:
            continue
        t1, t2 = pts[-2], pts[-1]
        m = (t2.price - t1.price) / (t2.idx - t1.idx)
        tl = TrendLine(kind, t1.idx, t1.price, t2.idx, t2.price, m, t2.price + m * (n_now - t2.idx),
                       2, False, False)
        others = pts[:-2] + ([st.pending] if st.pending and st.pending.kind == k else [])
        for s in others:
            if abs(s.price - tl.at(s.idx)) <= cfg.trendline_touch_atr * st.atr[s.idx]:
                tl.touches += 1
        tl.strong = tl.touches >= 3
        idx = np.arange(t2.idx + 1, len(df))
        if len(idx):
            line = tl.at(idx)
            tl.broken = bool(np.any(c[idx] > line)) if k == +1 else bool(np.any(c[idx] < line))
        res.append(tl)
    wedge = False
    if len(res) == 2:
        r, s = res
        wedge = (r.slope - s.slope) < 0 and r.value_now > s.value_now
    return res, wedge


# ----------------------------------------------------------------------------
# Fibonacci
# ----------------------------------------------------------------------------
RETR = (0.236, 0.382, 0.5, 0.618, 0.786)


def fib_levels(st: Structure, tf: str, bias: int) -> List[Level]:
    sw = st.swings
    out = []
    if len(sw) < 2:
        return out
    a, b = sw[-2], sw[-1]                     # last completed leg a -> b
    for r in RETR:
        p = b.price + r * (a.price - b.price)
        out.append(Level("Fibonacci", p, p, tf, f"{tf} {r * 100:.1f}% retr {a.price:.5f}->{b.price:.5f}"))
    # extension 1.272 / 1.618 of the last corrective (counter-bias) swing
    want = -bias if bias != NONE else None
    legs = [(sw[i], sw[i + 1]) for i in range(len(sw) - 1)]
    for A, B in reversed(legs):
        leg_dir = 1 if B.price > A.price else -1
        if want is None or leg_dir == want:
            for r in (1.272, 1.618):
                p = B.price - r * (B.price - A.price)
                out.append(Level("Fibonacci", p, p, tf, f"{tf} {r} ext of {A.price:.5f}->{B.price:.5f}"))
            break
    return out


def elliott_levels(ec: ElliottCount) -> List[Level]:
    if not ec.valid:
        return []
    out = []
    if ec.invalidation is not None:
        out.append(Level("Elliott", ec.invalidation, ec.invalidation, "H4", "EW invalidation"))
    if ec.wave4_zone:
        out.append(Level("Elliott", ec.wave4_zone[0], ec.wave4_zone[1], "H4", "EW wave-iv zone 23.6-50%"))
    for i, p in enumerate(ec.wave5_targets):
        out.append(Level("Elliott", p, p, "H4", "EW v = i" if i == 0 else "EW v = 0.618 x (0->iii)"))
    for r, p in ec.higher_degree_ext.items():
        out.append(Level("Elliott", p, p, "D1", f"EW higher-degree {r} ext"))
    return out


def round_levels(price: float, cfg: SOPConfig) -> List[Level]:
    step = cfg.round_step_pips * cfg.pip
    span = cfg.round_span_pips * cfg.pip
    k0, k1 = int(np.floor((price - span) / step)), int(np.ceil((price + span) / step))
    return [Level("Round", k * step, k * step, "-", f"round {k * step:.4f}") for k in range(k0, k1 + 1)]


# ----------------------------------------------------------------------------
# 2C Cluster and score
# ----------------------------------------------------------------------------
def cluster(levels: List[Level], price: float, cfg: SOPConfig):
    tol, cap = cfg.cluster_pips * cfg.pip, cfg.max_zone_pips * cfg.pip
    items = sorted(levels, key=lambda x: x.lo)
    zones: List[Zone] = []
    for it in items:
        z = zones[-1] if zones else None
        if z is not None and it.lo - z.hi <= tol:
            new_lo, new_hi = z.lo, max(z.hi, it.hi)
            if new_hi - new_lo <= max(cap, it.hi - it.lo, z.hi - z.lo):
                z.hi = new_hi
                z.items.append(it)
                continue
        zones.append(Zone(it.lo, it.hi, [it]))
    res = sorted([z for z in zones if z.mid > price], key=lambda z: z.lo)
    sup = sorted([z for z in zones if z.mid <= price], key=lambda z: -z.hi)
    for i, z in enumerate(res):
        z.name = f"R{i + 1}"
    for i, z in enumerate(sup):
        z.name = f"S{i + 1}"
    return zones, res, sup


def build_levels(h4: pd.DataFrame, d1: pd.DataFrame, st_h4: Structure, st_d1: Structure,
                 ec: ElliottCount, bias: int, price: float, cfg: SOPConfig) -> LevelsResult:
    span = cfg.round_span_pips * cfg.pip
    snd = supply_demand(h4, st_h4.atr, cfg, "H4") + supply_demand(d1, st_d1.atr, cfg, "D1", 150)
    lv: List[Level] = []
    cap = cfg.max_zone_pips * cfg.pip
    for z in snd:
        if z.status == "broken":
            continue
        tag = f"{z.tf} {z.kind} {z.pattern} ({z.status})"
        if z.hi - z.lo <= cap:
            lv.append(Level("SnD", z.lo, z.hi, z.tf, tag))
        else:   # very wide base: score its proximal and distal lines separately
            lv.append(Level("SnD", z.proximal, z.proximal, z.tf, tag + " proximal"))
            lv.append(Level("SnD", z.distal, z.distal, z.tf, tag + " distal"))
    lv += sbr_levels(h4, st_h4, "H4") + sbr_levels(d1, st_d1, "D1", 150)
    tls, wedge = trendlines(h4, st_h4, cfg)
    for t in tls:
        if not t.broken:
            lv.append(Level("Trendline", t.value_now, t.value_now, "H4",
                            f"H4 {t.kind} TL{' (strong)' if t.strong else ''}"))
    lv += fib_levels(st_h4, "H4", bias) + fib_levels(st_d1, "D1", bias)
    lv += elliott_levels(ec)
    lv += round_levels(price, cfg)
    lv = [x for x in lv if abs(x.lo - price) <= span or abs(x.hi - price) <= span]
    zones, res, sup = cluster(lv, price, cfg)
    return LevelsResult(snd, tls, lv, zones, res, sup, wedge)
