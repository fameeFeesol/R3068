"""Step 5 - Position sizing (5A) and account guard (5B).

    Lots = Equity x Risk% / (SL pips x pip value per lot)

The guard moves price from the current quote to the NEW order's stop loss and
re-values every position / pending order on the symbol along that path,
honouring each one's own SL and TP, then checks margin level and open risk.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional

from .config import SOPConfig
from .structure import BUY, SELL


@dataclass
class SymbolSpec:
    name: str = "EURUSDmicro"
    digits: int = 5
    point: float = 0.00001
    tick_size: float = 0.00001
    tick_value: float = 0.01          # account currency per tick per 1 lot (micro: 1,000 units)
    contract_size: float = 1000.0
    volume_min: float = 0.01
    volume_max: float = 100.0
    volume_step: float = 0.01
    margin_per_lot: float = 0.0       # account currency per 1 lot at current price (0 -> use leverage)
    leverage: float = 1000.0

    def pip_value_per_lot(self, pip: float) -> float:
        return self.tick_value * pip / self.tick_size

    def margin(self, volume: float, price: float) -> float:
        if self.margin_per_lot > 0:
            return self.margin_per_lot * volume
        return volume * self.contract_size * price / self.leverage

    def pnl(self, direction: int, volume: float, open_price: float, price: float) -> float:
        return direction * (price - open_price) / self.tick_size * self.tick_value * volume


@dataclass
class Position:
    ticket: int
    direction: int                    # +1 buy, -1 sell
    volume: float
    price_open: float
    sl: float = 0.0
    tp: float = 0.0
    symbol: str = "EURUSDmicro"
    risk_money: Optional[float] = None   # supplied by the feed for other symbols


@dataclass
class PendingOrder:
    ticket: int
    direction: int
    volume: float
    price: float
    sl: float = 0.0
    tp: float = 0.0
    symbol: str = "EURUSDmicro"


@dataclass
class Account:
    equity: float
    balance: float
    margin: float
    stopout_level: float = 20.0       # percent (XM: 20 %)
    stopout_is_percent: bool = True
    currency: str = "USD"


@dataclass
class LotSize:
    sl_pips: float
    pip_value: float
    risk_money: float
    raw: float
    lots: float
    actual_risk_money: float
    note: str = ""


def lot_size(equity: float, sl_pips: float, spec: SymbolSpec, cfg: SOPConfig) -> LotSize:
    pv = spec.pip_value_per_lot(cfg.pip)
    risk = equity * cfg.risk_pct / 100.0
    raw = risk / (sl_pips * pv) if sl_pips > 0 else 0.0
    steps = math.floor(raw / spec.volume_step + 1e-9)
    lots = round(steps * spec.volume_step, 8)
    note = ""
    if lots < spec.volume_min:
        note = (f"raw {raw:.4f} lot < minimum {spec.volume_min}: the minimum lot would risk "
                f"{spec.volume_min * sl_pips * pv / equity * 100:.2f}% - skip or tighten")
        lots = 0.0
    lots = min(lots, spec.volume_max)
    return LotSize(sl_pips, pv, risk, raw, lots, lots * sl_pips * pv, note)


@dataclass
class GuardLine:
    ref: str
    detail: str
    pnl_change: float
    margin_after: float


@dataclass
class GuardResult:
    passed: bool
    sim_price: float
    equity_now: float
    projected_equity: float
    margin_now: float
    projected_margin: float
    projected_ml: float
    ml_floor: float
    open_risk_money: float
    open_risk_pct: float
    reasons: List[str] = field(default_factory=list)
    lines: List[GuardLine] = field(default_factory=list)
    stopout_price: Optional[float] = None


def _between(x: float, a: float, b: float) -> bool:
    return min(a, b) <= x <= max(a, b)


def account_guard(acc: Account, spec: SymbolSpec, positions: List[Position], orders: List[PendingOrder],
                  new_dir: int, new_entry: float, new_sl: float, new_lots: float, cur_price: float,
                  cfg: SOPConfig) -> GuardResult:
    sim = new_sl
    eq_delta = 0.0
    margin = acc.margin
    lines: List[GuardLine] = []
    reasons: List[str] = []
    open_risk = 0.0
    for p in positions:
        same = p.symbol == spec.name
        if not same:
            if p.risk_money is not None:
                open_risk += max(p.risk_money, 0.0)
            continue
        if not p.sl:
            reasons.append(f"position #{p.ticket} ({'buy' if p.direction == BUY else 'sell'} {p.volume} @ "
                           f"{p.price_open:.5f}) has no stop loss")
        else:
            open_risk += max(-spec.pnl(p.direction, p.volume, cur_price, p.sl), 0.0)
        m_pos = spec.margin(p.volume, p.price_open)
        exits = [(lvl, nm) for lvl, nm in ((p.sl, "SL"), (p.tp, "TP")) if lvl and _between(lvl, cur_price, sim)]
        if exits:
            lvl, nm = min(exits, key=lambda x: abs(x[0] - cur_price))
            d_pnl = spec.pnl(p.direction, p.volume, cur_price, lvl)
            margin -= m_pos
            lines.append(GuardLine(f"#{p.ticket}", f"closes at its {nm} {lvl:.5f}", d_pnl, 0.0))
        else:
            d_pnl = spec.pnl(p.direction, p.volume, cur_price, sim)
            lines.append(GuardLine(f"#{p.ticket}", f"{'buy' if p.direction == BUY else 'sell'} {p.volume} @ "
                                   f"{p.price_open:.5f} floats to {sim:.5f}", d_pnl, m_pos))
        eq_delta += d_pnl
    for o in orders:
        if o.symbol != spec.name:
            continue
        if o.sl:
            open_risk += max(-spec.pnl(o.direction, o.volume, o.price, o.sl), 0.0)
        else:
            reasons.append(f"pending order #{o.ticket} has no stop loss")
        if not _between(o.price, cur_price, sim):
            continue
        if o.sl and _between(o.sl, o.price, sim):
            d_pnl = spec.pnl(o.direction, o.volume, o.price, o.sl)
            lines.append(GuardLine(f"order #{o.ticket}", f"fills {o.price:.5f}, stopped {o.sl:.5f}", d_pnl, 0.0))
        else:
            d_pnl = spec.pnl(o.direction, o.volume, o.price, sim)
            m = spec.margin(o.volume, o.price)
            margin += m
            lines.append(GuardLine(f"order #{o.ticket}", f"fills {o.price:.5f}, floats to {sim:.5f}", d_pnl, m))
        eq_delta += d_pnl
    # the new order itself, held until the instant its stop is touched (worst point)
    new_pnl = spec.pnl(new_dir, new_lots, new_entry, sim)
    new_margin = spec.margin(new_lots, new_entry)
    margin += new_margin
    eq_delta += new_pnl
    lines.append(GuardLine("NEW", f"{'buy' if new_dir == BUY else 'sell'} {new_lots} @ {new_entry:.5f} to SL "
                           f"{sim:.5f}", new_pnl, new_margin))
    open_risk += max(-new_pnl, 0.0)
    proj_eq = acc.equity + eq_delta
    ml = proj_eq / margin * 100.0 if margin > 0 else float("inf")
    floor = cfg.stopout_mult * acc.stopout_level
    if acc.stopout_is_percent:
        if ml < floor:
            reasons.append(f"projected margin level {ml:.0f}% < {cfg.stopout_mult:g} x stop-out "
                           f"{acc.stopout_level:g}% = {floor:.0f}%")
    elif proj_eq < floor:
        reasons.append(f"projected equity {proj_eq:.2f} < {cfg.stopout_mult:g} x stop-out {acc.stopout_level:.2f}")
    if proj_eq <= 0:
        reasons.append(f"projected equity {proj_eq:.2f} <= 0 (account wiped before the stop)")
    risk_pct = open_risk / acc.equity * 100 if acc.equity > 0 else float("inf")
    if risk_pct > cfg.max_open_risk_pct:
        reasons.append(f"total open risk {risk_pct:.1f}% > {cfg.max_open_risk_pct:g}%")
    g = GuardResult(not reasons, sim, acc.equity, proj_eq, acc.margin, margin, ml, floor,
                    open_risk, risk_pct, reasons, lines)
    g.stopout_price = stopout_price(acc, spec, positions, cur_price)
    return g


def stopout_price(acc: Account, spec: SymbolSpec, positions: List[Position], cur_price: float):
    """Price where the margin level of the EXISTING book reaches the stop-out level.

    Equity is linear in price:  Eq(x) = Eq0 + k (x - x0),  k = sum(dir * lots * tick_value / tick_size)
    Stop-out when Eq(x) = SO% x Margin  ->  x = x0 + (SO% x Margin - Eq0) / k
    (positions' own SLs ignored - this is the 'no stop' worst case).
    """
    k = sum(p.direction * p.volume * spec.tick_value / spec.tick_size
            for p in positions if p.symbol == spec.name)
    if k == 0 or not acc.stopout_is_percent or acc.margin <= 0:
        return None
    return cur_price + (acc.stopout_level / 100.0 * acc.margin - acc.equity) / k
