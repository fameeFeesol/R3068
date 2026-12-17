"""Run the full SOP (Steps 1-5) on one snapshot of closed bars."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import entry as E
from . import levels as LV
from . import momentum as M
from . import risk as R
from .config import SOPConfig
from .structure import BUY, NONE, SELL, ElliottCount, Structure, elliott, market_structure

TFS = ("W1", "D1", "H4", "H1", "M15", "M5")


@dataclass
class MarketData:
    bars: Dict[str, pd.DataFrame]       # closed bars per timeframe, oldest first
    bid: float
    ask: float
    time: object = None

    @property
    def mid(self):
        return (self.bid + self.ask) / 2


@dataclass
class StepResult:
    passed: bool
    summary: str


@dataclass
class SOPResult:
    cfg: SOPConfig
    md: MarketData
    structures: Dict[str, Structure]
    bias: int
    elliott: ElliottCount
    levels: LV.LevelsResult
    key_res: List[LV.Zone]
    key_sup: List[LV.Zone]
    big: Dict[str, M.BigCandles]
    speed: Dict[str, M.LegSpeed]
    boxes: Dict[str, Optional[M.Box]]
    wyck: Dict[str, M.Wyckoff]
    ob: Optional[M.OrderBlock]
    fvg: List[M.FVG]
    liq: List[M.Liquidity]
    dr: Optional[M.DealingRange]
    score: M.Scorecard
    plan_a: E.Plan
    plan_b: E.Plan
    chosen: Optional[E.Plan]
    lots: Optional[R.LotSize]
    guard: Optional[R.GuardResult]
    spread_pips: float
    steps: Dict[str, StepResult] = field(default_factory=dict)
    verdict: str = ""


def _vote(votes, factor, tf, w, side, detail):
    votes.append(M.Vote(factor, tf, w, int(side), detail))


def run_sop(md: MarketData, cfg: SOPConfig = None, account: R.Account = None, spec: R.SymbolSpec = None,
            positions: List[R.Position] = (), orders: List[R.PendingOrder] = ()) -> SOPResult:
    cfg = cfg or SOPConfig()
    spec = spec or R.SymbolSpec(name=cfg.symbol)
    b = md.bars
    price = md.mid
    spread_pips = cfg.pips(md.ask - md.bid)

    # ---------------- Step 1 ------------------------------------------------
    st = {tf: market_structure(b[tf], tf, cfg) for tf in TFS if tf in b}
    d1, h4 = st["D1"].trend, st["H4"].trend
    bias = d1 if (d1 == h4 and d1 != NONE) else NONE
    ec = elliott(st["H4"], bias, st["D1"])
    steps = {}
    if bias == NONE:
        steps["1"] = StepResult(False, f"D1 {st['D1'].label} vs H4 {st['H4'].label}: no agreement -> no trade")
    else:
        steps["1"] = StepResult(True, f"bias {'SELL' if bias == SELL else 'BUY'}; Elliott {ec.state}"
                                + (f"; invalidation {ec.invalidation:.5f}" if ec.valid else ""))

    # ---------------- Step 2 ------------------------------------------------
    lv = LV.build_levels(b["H4"], b["D1"], st["H4"], st["D1"], ec, bias, price, cfg)
    key_res = [z for z in lv.resistance if z.score >= cfg.key_zone_score]
    key_sup = [z for z in lv.support if z.score >= cfg.key_zone_score]
    trade_side = key_res if bias == SELL else key_sup if bias == BUY else []
    opp_side = key_sup if bias == SELL else key_res if bias == BUY else []
    atr4 = st["H4"].atr[-1]
    room_ok = True
    room_txt = "no opposite key zone"
    if opp_side:
        z = opp_side[0]
        room = abs(price - (z.hi if bias == SELL else z.lo))
        room_ok = room >= atr4
        room_txt = f"next opposite key zone {z.name} {cfg.pips(room):.0f} pips away (need >= 1 x ATR H4 = {cfg.pips(atr4):.0f})"
    steps["2"] = StepResult(bias != NONE and bool(trade_side) and room_ok,
                            f"{len(key_res)} key R / {len(key_sup)} key S zones; {room_txt}")

    # ---------------- Step 3 ------------------------------------------------
    votes: List[M.Vote] = []
    big, speed, boxes, wy = {}, {}, {}, {}
    fv = M.fvgs(b["H4"], "H4") + M.fvgs(b["H1"], "H1")
    liq = M.liquidity(b["H4"], st["H4"], cfg, "H4") + M.liquidity(b["H1"], st["H1"], cfg, "H1")
    ob = M.order_block(b["H4"], st["H4"], "H4")
    dr = M.dealing_range(st["H4"])
    for tf, w, nbars, rmin in (("H4", cfg.weight_h4, cfg.momentum_bars_h4, cfg.range_min_bars_h4),
                               ("H1", cfg.weight_h1, cfg.momentum_bars_h1, cfg.range_min_bars_h1)):
        df, s = b[tf], st[tf]
        _vote(votes, "structure", tf, w, s.trend, s.label)
        bc = M.big_candles(df, cfg, tf, nbars, bias)
        big[tf] = bc
        _vote(votes, "big candles", tf, w, M._cmp(bc.seller_pips, bc.buyer_pips),
              f"sellers {bc.seller_pips:.0f} pips ({bc.count_sell}) vs buyers {bc.buyer_pips:.0f} ({bc.count_buy})")
        if bc.traps:
            _vote(votes, "trap", tf, w, bias, f"{len(bc.traps)} counter-trend big candle(s) fully retraced")
        ls = M.leg_speed(df, s, cfg, tf)
        speed[tf] = ls
        fast = ls.impulse_dir if ls.impulse_speed >= ls.counter_speed else ls.counter_dir
        _vote(votes, "leg speed", tf, w, fast,
              f"last leg {ls.impulse_speed:.1f} vs current {ls.counter_speed:.1f} pips/bar")
        bx = M.sideways(df, s.atr, cfg, tf, rmin)
        boxes[tf] = bx
        _vote(votes, "range breakout", tf, w, bx.breakout_dir if bx else NONE,
              (f"box {bx.lo:.5f}-{bx.hi:.5f} -> " + {SELL: "broke down", BUY: "broke up", NONE: "no breakout"}[bx.breakout_dir])
              if bx else "no qualifying range")
        wk = M.wyckoff(df, s, cfg, tf, nbars, key_res, key_sup, bx)
        wy[tf] = wk
        _vote(votes, "Wyckoff", tf, w, wk.side, "; ".join(e[1] for e in wk.events[-3:]) or "no event")
        recent = [g for g in fv if g.tf == tf and g.idx >= len(df) - nbars]
        nb, nu = sum(g.direction == SELL for g in recent), sum(g.direction == BUY for g in recent)
        _vote(votes, "FVG displacement", tf, w, M._cmp(nb, nu), f"{nb} bearish vs {nu} bullish FVGs")
    if ob is not None:
        _vote(votes, "order block", "H4", cfg.weight_h4, ob.direction if not ob.invalid else NONE,
              f"{'bearish' if ob.direction == SELL else 'bullish'} OB {ob.lo:.5f}-{ob.hi:.5f}"
              + (" (invalidated)" if ob.invalid else ""))
    if dr is not None:
        pos = dr.position_pct(price)
        _vote(votes, "premium/discount", "H4", cfg.weight_h4, SELL if pos > 50 else BUY if pos < 50 else NONE,
              f"price at {pos:.0f}% of {dr.lo:.5f}-{dr.hi:.5f}")
    sc = M.Scorecard(votes)
    ctrl = sc.seller_pct if bias == SELL else sc.buyer_pct if bias == BUY else 0
    steps["3"] = StepResult(bias != NONE and ctrl >= cfg.control_pct,
                            f"Seller {sc.seller_pts} pts / Buyer {sc.buyer_pts} pts -> Seller% {sc.seller_pct:.0f}, "
                            f"Buyer% {sc.buyer_pct:.0f}")

    # ---------------- Step 4 ------------------------------------------------
    tr = []
    swept, lvl, _ = E.swept_liquidity(b["H1"], st["H1"], liq, bias, cfg) if bias != NONE else (False, None, "")
    for tf in ("M15", "M5"):
        if tf in b and bias != NONE:
            tr += E.triggers(b[tf], st[tf], tf, bias, lvl, cfg)
    pa = E.plan_a(bias, price, b["H1"], st["H1"], st["H4"], dr, lv.zones, lv.support, lv.resistance,
                  ec, liq, ob, fv, lv.levels, tr, spread_pips, cfg)
    tl_h1, _ = LV.trendlines(b["H1"], st["H1"], cfg)
    tl_sup = next((t for t in tl_h1 if t.kind == ("support" if bias == SELL else "resistance")), None)
    pb = E.plan_b(bias, price, b["H1"], st["H1"], st["H4"], lv.support, lv.resistance, ec, liq, fv,
                  lv.levels, tl_sup, spread_pips, cfg, pa.zone)
    pb.triggers = tr
    # Plan A by default; Plan B when it is armed and Plan A is not (price never reached the A zone)
    if pa.armed:
        chosen = pa
    elif pb.armed:
        chosen = pb
    else:
        chosen = pa if pa.available else (pb if pb.available else None)
    spread_ok = spread_pips <= cfg.max_spread_pips
    if chosen is None:
        steps["4"] = StepResult(False, "no plan available")
    else:
        rr_ok = chosen.rr_tp2 >= cfg.min_rr
        ok = chosen.armed and chosen.triggered and rr_ok and spread_ok and not chosen.cancelled
        bits = [f"{chosen.name}: {'armed' if chosen.armed else 'not armed'}",
                f"trigger {'YES' if chosen.triggered else 'no'}",
                ("RR(TP2) n/a - no TP2" if chosen.tp2 is None else f"RR(TP2) {chosen.rr_tp2:.2f}"), f"spread {spread_pips:.1f} pips"]
        if chosen.cancelled:
            bits.append("CANCELLED by H1 close beyond zone")
        steps["4"] = StepResult(ok, "; ".join(bits))

    # ---------------- Step 5 ------------------------------------------------
    lots = guard = None
    if chosen is not None and chosen.sl is not None and account is not None:
        lots = R.lot_size(account.equity, cfg.pips(abs(chosen.sl - chosen.entry)), spec, cfg)
        guard = R.account_guard(account, spec, list(positions), list(orders), bias, chosen.entry, chosen.sl,
                                lots.lots or spec.volume_min, price, cfg)
        steps["5"] = StepResult(guard.passed and lots.lots > 0,
                                f"lots {lots.lots:.2f}; guard {'PASS' if guard.passed else 'BLOCK: ' + '; '.join(guard.reasons)}")
    else:
        steps["5"] = StepResult(False, "no plan to size" if chosen is None else "no account snapshot")

    res = SOPResult(cfg, md, st, bias, ec, lv, key_res, key_sup, big, speed, boxes, wy, ob, fv, liq, dr, sc,
                    pa, pb, chosen, lots, guard, spread_pips, steps)
    res.verdict = verdict(res)
    return res


def verdict(r: SOPResult) -> str:
    s = r.steps
    side = "SELL" if r.bias == SELL else "BUY"
    for k in ("1", "2", "3"):
        if not s[k].passed:
            return f"NO TRADE - Step {k} failed: {s[k].summary}"
    if s.get("5") and r.guard is not None and not r.guard.passed:
        return "NO TRADE - Step 5 account guard BLOCK (overrides every earlier step)"
    if not s["4"].passed:
        p = r.chosen
        if p is not None and p.armed and not p.triggered:
            return f"ARMED {side} - wait for an M5/M15 trigger in {p.zone[0]:.5f}-{p.zone[1]:.5f}"
        return f"WAIT - Step 4: {s['4'].summary}"
    if not s["5"].passed:
        return f"NO TRADE - Step 5: {s['5'].summary}"
    p = r.chosen
    return (f"{side} {r.lots.lots:.2f} lots @ {p.entry:.5f}  SL {p.sl:.5f}  TP1 {p.tp1:.5f}  "
            f"TP2 {p.tp2:.5f}  RR {p.rr_tp2:.2f}")
