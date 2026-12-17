"""Step 4 - Entry. Rules are written for sells and mirrored for buys via d = bias (-1 / +1)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import pandas as pd

from .config import SOPConfig
from .levels import Level, Zone
from .momentum import FVG, DealingRange, Liquidity, OrderBlock
from .structure import BUY, NONE, SELL, ElliottCount, Structure


@dataclass
class Trigger:
    tf: str
    idx: int
    name: str
    time: object = None


@dataclass
class Plan:
    name: str
    available: bool = False
    conditions: dict = field(default_factory=dict)     # name -> (ok, detail)
    zone: Optional[tuple] = None                       # (lo, hi) entry area
    entries: List[float] = field(default_factory=list)
    entry: Optional[float] = None                      # average entry
    sl: Optional[float] = None
    sl_basis: str = ""
    tp1: Optional[float] = None
    tp1_basis: str = ""
    tp2: Optional[float] = None
    tp2_basis: str = ""
    tp3: Optional[float] = None
    tp3_basis: str = ""
    rr_tp2: float = float("nan")
    triggers: List[Trigger] = field(default_factory=list)
    cancelled: bool = False
    note: str = ""

    @property
    def armed(self) -> bool:
        return self.available and all(ok for ok, _ in self.conditions.values())

    @property
    def triggered(self) -> bool:
        return bool(self.triggers)

    @property
    def sl_pips(self):
        return None if self.sl is None or self.entry is None else abs(self.sl - self.entry)


# ----------------------------------------------------------------------------
def _beyond(a: float, b: float, d: int) -> bool:
    """True when price a is further in direction d than b (d=-1: a < b)."""
    return (a - b) * d > 0


def swept_liquidity(h1: pd.DataFrame, st_h1: Structure, liq: List[Liquidity], bias: int,
                    cfg: SOPConfig):
    """SOP 4A-5: opposite-side liquidity (equal highs or the prior H1 high for sells)
    traded through within the last N H1 bars, with the last close back inside."""
    h, l, c = (h1[k].to_numpy() for k in ("high", "low", "close"))
    n = len(h1)
    lb = slice(max(0, n - cfg.sweep_lookback_h1), n)
    k = +1 if bias == SELL else -1
    cands = []
    for q in liq:     # any equal highs/lows (H4 or H1); the H1 wick/close test below decides the sweep
        if q.kind == ("BSL" if bias == SELL else "SSL"):
            cands.append((q.price, f"{q.tf} equal {'highs' if k == 1 else 'lows'} {q.price:.5f}"))
    prior = [s for s in st_h1.swings if s.kind == k]
    if prior:
        cands.append((prior[-1].price, f"prior H1 swing {'high' if k == 1 else 'low'} {prior[-1].price:.5f}"))
    for lvl, txt in cands:
        if bias == SELL and h[lb].max() > lvl and c[-1] < lvl:
            return True, lvl, txt
        if bias == BUY and l[lb].min() < lvl and c[-1] > lvl:
            return True, lvl, txt
    return False, None, "no " + ("buy" if bias == SELL else "sell") + "-side liquidity swept in the last " \
        f"{cfg.sweep_lookback_h1} H1 bars"


def triggers(df: pd.DataFrame, st: Structure, tf: str, bias: int, swept_level: Optional[float],
             cfg: SOPConfig) -> List[Trigger]:
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    n = len(df)
    t = df["time"].to_numpy()
    out = []
    lows = [s for s in st.swings if s.kind == -1]
    highs = [s for s in st.swings if s.kind == +1]
    for k in range(max(1, n - cfg.trigger_lookback), n):
        if bias == SELL:
            if c[k] < o[k] and c[k - 1] > o[k - 1] and o[k] >= c[k - 1] and c[k] <= o[k - 1]:
                out.append(Trigger(tf, k, "bearish engulfing", t[k]))
            if swept_level is not None and h[k] > swept_level and c[k] < swept_level:
                out.append(Trigger(tf, k, f"upthrust wick back below {swept_level:.5f}", t[k]))
            hl = [s for s in lows if s.idx < k]
            if len(hl) >= 2 and hl[-1].price > hl[-2].price and c[k] < hl[-1].price <= c[k - 1]:
                out.append(Trigger(tf, k, f"{tf} CHoCH: close below HL {hl[-1].price:.5f}", t[k]))
        else:
            if c[k] > o[k] and c[k - 1] < o[k - 1] and o[k] <= c[k - 1] and c[k] >= o[k - 1]:
                out.append(Trigger(tf, k, "bullish engulfing", t[k]))
            if swept_level is not None and l[k] < swept_level and c[k] > swept_level:
                out.append(Trigger(tf, k, f"spring wick back above {swept_level:.5f}", t[k]))
            lh = [s for s in highs if s.idx < k]
            if len(lh) >= 2 and lh[-1].price < lh[-2].price and c[k] > lh[-1].price >= c[k - 1]:
                out.append(Trigger(tf, k, f"{tf} CHoCH: close above LH {lh[-1].price:.5f}", t[k]))
    return out


def _targets(plan: Plan, bias: int, sup: List[Zone], res: List[Zone], fv: List[FVG],
             liq: List[Liquidity], st_h4: Structure, ec: ElliottCount, levels: List[Level],
             cfg: SOPConfig):
    d = bias
    e = plan.entry
    near_edge = plan.zone[0] if d == SELL else plan.zone[1]       # zone bottom for sells
    # TP1: nearest opposing zone (score >= 3) or unfilled FVG beyond the entry area
    c1 = []
    for z in (sup if d == SELL else res):
        edge = z.hi if d == SELL else z.lo
        if z.score >= 3 and _beyond(edge, near_edge, d):
            c1.append((edge, f"{z.name} ({z.score}) {z.lo:.5f}-{z.hi:.5f}"))
    for g in fv:
        edge = g.hi if d == SELL else g.lo
        if not g.filled and _beyond(edge, near_edge, d):
            c1.append((edge, f"{g.tf} unfilled FVG {g.lo:.5f}-{g.hi:.5f}"))
    if c1:
        plan.tp1, plan.tp1_basis = min(c1, key=lambda x: abs(x[0] - e))
    # TP2: opposite-side liquidity (equal lows for sells), else the dealing-range extreme
    ref = plan.tp1 if plan.tp1 is not None else e
    c2 = [(q.price, f"{q.tf} equal {'lows' if d == SELL else 'highs'} {q.price:.5f}")
          for q in liq if q.kind == ("SSL" if d == SELL else "BSL") and not q.swept and _beyond(q.price, ref, d)]
    ext = [s for s in st_h4.swings if s.kind == (-1 if d == SELL else +1)]
    if ext and _beyond(ext[-1].price, ref, d):
        c2.append((ext[-1].price, f"H4 swing {'low' if d == SELL else 'high'} {ext[-1].price:.5f} (liquidity)"))
    if c2:
        plan.tp2, plan.tp2_basis = min(c2, key=lambda x: abs(x[0] - e))
    # TP3: wave-v target or extension cluster
    ref = plan.tp2 if plan.tp2 is not None else ref
    if ec.valid and ec.wave5_targets:
        beyond = [p for p in ec.wave5_targets if _beyond(p, ref, d)]
        if beyond:
            plan.tp3 = float(np.mean(beyond))
            plan.tp3_basis = "wave-v projection(s) " + ", ".join(f"{p:.5f}" for p in beyond)
    if plan.tp3 is None:
        exts = [x.lo for x in levels if x.method == "Fibonacci" and "ext" in x.label and _beyond(x.lo, ref, d)]
        if exts:
            plan.tp3 = min(exts, key=lambda p: abs(p - ref))
            plan.tp3_basis = "nearest Fibonacci extension beyond TP2"
    if plan.tp2 is not None and plan.sl is not None:
        plan.rr_tp2 = abs(e - plan.tp2) / abs(plan.sl - e)


def sl_buffer(atr_h4_now: float, spread_pips: float, cfg: SOPConfig) -> float:
    return max(cfg.sl_buffer_pips * cfg.pip, cfg.sl_buffer_atr * atr_h4_now) + spread_pips * cfg.pip


# ----------------------------------------------------------------------------
def plan_a(bias: int, price: float, h1: pd.DataFrame, st_h1: Structure, st_h4: Structure,
           dr: Optional[DealingRange], zones: List[Zone], sup: List[Zone], res: List[Zone],
           ec: ElliottCount, liq: List[Liquidity], ob: Optional[OrderBlock], fv: List[FVG],
           levels: List[Level], trig: List[Trigger], spread_pips: float, cfg: SOPConfig) -> Plan:
    p = Plan("Plan A - pullback into " + ("supply" if bias == SELL else "demand"))
    if bias == NONE or dr is None:
        p.note = "no bias or no dealing range"
        return p
    d = bias
    ote = dr.ote(d, cfg.ote_low, cfg.ote_high)
    in_ote = ote[0] <= price <= ote[1]
    p.conditions["1 price inside OTE 62-79%"] = (
        in_ote, f"OTE {ote[0]:.5f}-{ote[1]:.5f}; price {price:.5f} = {dr.position_pct(price):.1f}% of range")
    key = [z for z in zones if z.score >= cfg.key_zone_score and z.hi >= ote[0] and z.lo <= ote[1]]
    kz = max(key, key=lambda z: (z.score, -abs(z.mid - price))) if key else None
    p.conditions["2 OTE overlaps key zone (>=4)"] = (
        kz is not None, f"{kz.name} score {kz.score} {kz.lo:.5f}-{kz.hi:.5f} [{', '.join(kz.methods)}]"
        if kz else "no key zone inside the OTE band")
    prem = price > dr.eq if d == SELL else price < dr.eq
    p.conditions["3 " + ("premium (above EQ)" if d == SELL else "discount (below EQ)")] = (
        prem, f"EQ {dr.eq:.5f}")
    if ec.valid and ec.invalidation is not None:
        ok4 = price < ec.invalidation if d == SELL else price > ec.invalidation
        p.conditions["4 inside Elliott invalidation"] = (ok4, f"invalidation {ec.invalidation:.5f}")
    else:
        p.conditions["4 inside Elliott invalidation"] = (True, "count invalid/absent - Elliott not used")
    swept, lvl, txt = swept_liquidity(h1, st_h1, liq, d, cfg)
    p.conditions["5 opposite liquidity swept"] = (swept, txt)
    # entry area = key zone intersected with OTE (fallback: the key zone)
    if kz is None:
        p.note = "Plan A not available: no key zone in OTE"
        return p
    lo, hi = max(kz.lo, ote[0]), min(kz.hi, ote[1])
    if hi - lo < 3 * cfg.pip:
        lo, hi = kz.lo, kz.hi
    p.available = True
    p.zone = (lo, hi)
    p.entries = [lo, (lo + hi) / 2, hi]
    p.entry = (lo + hi) / 2
    # stop: beyond the OB distal or the last H4 swing (whichever is nearest beyond the zone)
    far = hi if d == SELL else lo
    cands = []
    if ob is not None and ob.direction == d and not ob.invalid and _beyond(ob.distal, far, -d):
        cands.append((ob.distal, f"H4 OB distal {ob.distal:.5f}"))
    sw = [s for s in st_h4.swings if s.kind == (+1 if d == SELL else -1)]
    for s in reversed(sw):
        if _beyond(s.price, far, -d):
            cands.append((s.price, f"last H4 {'lower high' if d == SELL else 'higher low'} {s.price:.5f}"))
            break
    if not cands:
        cands.append((far, "entry-zone edge (no OB / swing beyond)"))
    base, basis = min(cands, key=lambda x: abs(x[0] - far))
    buf = sl_buffer(st_h4.atr[-1], spread_pips, cfg)
    p.sl = base - d * buf
    p.sl_basis = f"{basis} + buffer {cfg.pips(buf):.1f} pips (incl. spread {spread_pips:.1f})"
    _targets(p, d, sup, res, fv, liq, st_h4, ec, levels, cfg)
    p.triggers = [t for t in trig]
    c = h1["close"].to_numpy()
    p.cancelled = bool(c[-1] > hi) if d == SELL else bool(c[-1] < lo)
    return p


def plan_b(bias: int, price: float, h1: pd.DataFrame, st_h1: Structure, st_h4: Structure,
           sup, res, ec, liq, fv, levels, tl_h1, spread_pips: float, cfg: SOPConfig,
           zone_a: Optional[tuple]) -> Plan:
    p = Plan("Plan B - " + ("breakdown" if bias == SELL else "breakout"))
    if bias == NONE:
        return p
    d = bias
    c = h1["close"].to_numpy()
    n = len(c)
    a1 = st_h1.atr[-1]
    k = -1 if d == SELL else +1                   # H1 higher low (sell) / lower high (buy)
    piv = [s for s in st_h1.swings if s.kind == k]
    level, basis, brk = None, "", None
    # the pivot must be a higher low (sells) / lower high (buys), as the SOP states
    if len(piv) >= 2 and (piv[-1].price - piv[-2].price) * d < 0:
        lv = piv[-1].price
        after = np.where((c[piv[-1].idx + 1:] - lv) * d > 0)[0]
        if len(after):
            level, basis, brk = lv, f"H1 close beyond last H1 {'higher low' if d == SELL else 'lower high'} {lv:.5f}", \
                piv[-1].idx + 1 + int(after[0])
    if level is None and tl_h1 is not None and np.sign(tl_h1.slope) == -d and tl_h1.broken:
        level, basis = tl_h1.value_now, f"H1 {'rising' if d == SELL else 'falling'} trendline {tl_h1.value_now:.5f} broken"
    p.conditions["1 H1 close through structure"] = (level is not None, basis or "no H1 close through structure yet")
    if level is None:
        return p
    retest = abs(price - level) <= cfg.retest_atr_mult * a1
    p.conditions["2 retest within 0.3 x ATR(H1)"] = (
        retest, f"|{price:.5f} - {level:.5f}| = {cfg.pips(abs(price - level)):.1f} pips vs {cfg.pips(cfg.retest_atr_mult * a1):.1f}")
    p.available = True
    p.entry = level
    p.zone = (level, level)
    p.entries = [level]
    opp = [s for s in st_h1.swings if s.kind == -k]
    base = opp[-1].price if opp else level
    buf = sl_buffer(st_h4.atr[-1], spread_pips, cfg)
    p.sl = base - d * buf
    p.sl_basis = f"last H1 swing {'high' if d == SELL else 'low'} {base:.5f} + buffer {cfg.pips(buf):.1f} pips"
    _targets(p, d, sup, res, fv, liq, st_h4, ec, levels, cfg)
    if zone_a is not None:
        p.note = "Plan B only if price never reaches the Plan A zone"
    return p
