"""Plain-text SOP report with every formula shown with its numbers substituted."""
from __future__ import annotations

from .momentum import SIDE
from .sop import SOPResult
from .structure import BUY, SELL


def _p(x):
    return "-" if x is None else f"{x:.5f}"


def render(r: SOPResult) -> str:
    cfg = r.cfg
    pp = cfg.pips
    L = []
    w = L.append
    b = r.md.bars
    w("=" * 78)
    w(f"SOP Structure-Wave-SMC  |  {cfg.symbol}  |  {r.md.time}  |  bid {r.md.bid:.5f} ask {r.md.ask:.5f} "
      f"spread {r.spread_pips:.1f} pips")
    w("=" * 78)

    # ---------------- Step 1
    w("\nSTEP 1 - TREND (market structure + Elliott)")
    for tf in ("W1", "D1", "H4", "H1"):
        s = r.structures[tf]
        hs = " , ".join(f"{x.price:.5f}" for x in s.last_highs)
        ls = " , ".join(f"{x.price:.5f}" for x in s.last_lows)
        w(f"  {tf:>3}: highs [{hs}]  lows [{ls}]  -> {s.label}"
          f"   BOS {_p(s.bos_level)}  CHoCH {_p(s.choch_level)}   ATR14 {pp(s.atr[-1]):.1f} pips")
    w(f"  Bias = D1 and H4 agree?  -> {'SELL' if r.bias == SELL else 'BUY' if r.bias == BUY else 'NO TRADE'}")
    ec = r.elliott
    if ec.points:
        names = ["P0", "P1", "P2", "P3", "P4", "P5", "P6"]
        pts = "  ".join(f"{names[i]}={p.price:.5f}{'*' if p.pending else ''}" for i, p in enumerate(ec.points))
        w(f"  Elliott (H4): {pts}   (* = pending extreme)")
        w("    wave lengths: " + ", ".join(f"{['i', 'ii', 'iii', 'iv', 'v', 'a'][i]} {pp(x):.1f} pips"
                                          for i, x in enumerate(ec.lengths)))
        p0, p1, p2 = (p.price for p in ec.points[:3])
        w(f"    Retracement% (ii) = |P2-P1| / |P1-P0| x 100 = |{p2:.5f}-{p1:.5f}| / |{p1:.5f}-{p0:.5f}| x 100"
          f" = {pp(abs(p2 - p1)):.1f}/{pp(abs(p1 - p0)):.1f} x 100 = {ec.retrace_ii_pct:.1f}%")
        for k, (ok, txt) in ec.rules.items():
            w(f"    [{'PASS' if ok else 'FAIL'}] {k}: {txt}")
        w(f"    state: {ec.state}; invalidation {_p(ec.invalidation)}; {ec.alternation}")
        if ec.wave4_zone:
            p2_, p3_ = ec.points[2].price, ec.points[3].price
            w(f"    wave-iv zone = P3 + (23.6..50%) x (P2-P3) = {p3_:.5f} + (0.236..0.5) x {pp(p2_ - p3_):+.1f} pips"
              f" = {ec.wave4_zone[0]:.5f} - {ec.wave4_zone[1]:.5f}")
        if ec.wave5_targets:
            w(f"    wave-v: v=i -> {ec.wave5_targets[0]:.5f};  v=0.618x(P0->P3) -> {ec.wave5_targets[1]:.5f}")
        if ec.v_cap:
            w(f"    wave-v cap (rule 2): {ec.v_cap:.5f}")
        if ec.higher_degree_ext:
            w("    higher degree (D1) wave-1 extensions from wave-2 end: "
              + ", ".join(f"{k} -> {v:.5f}" for k, v in ec.higher_degree_ext.items()))
    else:
        w(f"  Elliott: {ec.state}")
    w(f"  >> Step 1 {'PASS' if r.steps['1'].passed else 'FAIL'}: {r.steps['1'].summary}")

    # ---------------- Step 2
    w("\nSTEP 2 - SUPPORT / RESISTANCE BY CONFLUENCE")
    for t in r.levels.trendlines:
        n = len(b["H4"]) - t.i2
        w(f"  H4 {t.kind} TL: m = (P2-P1)/bars = ({t.p2:.5f}-{t.p1:.5f})/{t.i2 - t.i1} = {pp(t.slope):+.2f} pips/bar;"
          f" TL_now = P2 + m x n = {t.p2:.5f} + {pp(t.slope):+.2f} x {n} = {t.value_now:.5f}"
          f"  touches {t.touches}{' STRONG' if t.strong else ''}{' BROKEN' if t.broken else ''}")
    if r.levels.wedge:
        w("  Wedge: H4 trendlines converge")
    fresh = [z for z in r.levels.snd if z.status != "broken"]
    w(f"  SnD zones: {len(r.levels.snd)} found, {len(fresh)} unbroken")
    for z in sorted(fresh, key=lambda z: abs((z.lo + z.hi) / 2 - r.md.mid))[:6]:
        w(f"    {z.tf} {z.kind:<6} {z.pattern}  proximal {z.proximal:.5f}  distal {z.distal:.5f}  {z.status}"
          f"{f' ({z.touches} touches)' if z.touches else ''}")
    w(f"  Zones (levels within {cfg.cluster_pips:g} pips merged; score = number of methods, max 6):")
    show = list(reversed(r.levels.resistance[:6])) + r.levels.support[:6]
    for z in show:
        tag = "BEST" if z.score >= cfg.best_zone_score else "KEY " if z.score >= cfg.key_zone_score else "    "
        w(f"   {tag} {z.name:<3} {z.lo:.5f}-{z.hi:.5f} ({pp(z.hi - z.lo):4.1f}p) score {z.score}  "
          f"[{', '.join(z.methods)}]")
        if z.score >= cfg.key_zone_score:
            for it in z.items:
                w(f"          - {it.method:<9} {it.label}")
        if z.name == "R1":
            w(f"   ---- price {r.md.mid:.5f} ----")
    w(f"  >> Step 2 {'PASS' if r.steps['2'].passed else 'FAIL'}: {r.steps['2'].summary}")

    # ---------------- Step 3
    w("\nSTEP 3 - MOMENTUM SCORECARD (H4 weight 2, H1 weight 1)")
    for tf, bc in r.big.items():
        ratio = "inf" if bc.buyer_pips == 0 else f"{bc.ratio:.2f}"
        w(f"  {tf} big candles (body >= {cfg.big_body_mult:g} x avg20) over {bc.bars} bars: sellers {bc.seller_pips:.1f} pips"
          f" / buyers {bc.buyer_pips:.1f} pips = ratio {ratio}; traps {len(bc.traps)}")
    for tf, ls in r.speed.items():
        w(f"  {tf} leg speed: last leg {ls.impulse_pips:.1f}p / {ls.impulse_bars} bars = {ls.impulse_speed:.2f} p/bar;"
          f" current {ls.counter_pips:.1f}p / {ls.counter_bars} = {ls.counter_speed:.2f} p/bar;"
          f" retrace {ls.retrace_pct:.0f}% -> {'corrective' if ls.corrective else 'impulsive'}")
    if r.dr:
        ote = r.dr.ote(r.bias or SELL, cfg.ote_low, cfg.ote_high)
        w(f"  Dealing range {r.dr.lo:.5f}-{r.dr.hi:.5f}: EQ = (H+L)/2 = {r.dr.eq:.5f}; OTE "
          f"{cfg.ote_low:.0%}-{cfg.ote_high:.0%} = {ote[0]:.5f}-{ote[1]:.5f}; price at {r.dr.position_pct(r.md.mid):.1f}%")
    if r.ob:
        w(f"  H4 order block: {'bearish' if r.ob.direction == SELL else 'bullish'} {r.ob.lo:.5f}-{r.ob.hi:.5f}"
          f" (distal {r.ob.distal:.5f}){' mitigated' if r.ob.mitigated else ''}{' INVALID' if r.ob.invalid else ''}")
    unf = [g for g in r.fvg if not g.filled]
    w(f"  Unfilled FVGs: {len(unf)} -> " + ", ".join(f"{g.tf} {'bear' if g.direction == SELL else 'bull'} "
                                                     f"{g.lo:.5f}-{g.hi:.5f}" for g in unf[-5:]))
    lq = [q for q in r.liq if not q.swept]
    w("  Resting liquidity: " + (", ".join(f"{q.tf} {q.kind} {q.price:.5f}" for q in lq[-6:]) or "none"))
    w("  Votes:")
    for v in r.score.votes:
        w(f"    {v.tf:<3} w{v.weight} {v.factor:<17} {SIDE[v.side]:<8} {v.detail}")
    s, bpts = r.score.seller_pts, r.score.buyer_pts
    w(f"  Seller% = sum seller / (sum seller + sum buyer) x 100 = {s} / ({s} + {bpts}) x 100 = {r.score.seller_pct:.1f}%")
    w(f"  Buyer%  = {bpts} / ({s} + {bpts}) x 100 = {r.score.buyer_pct:.1f}%   (need >= {cfg.control_pct:g}% with bias)")
    w(f"  >> Step 3 {'PASS' if r.steps['3'].passed else 'FAIL'}: {r.steps['3'].summary}")

    # ---------------- Step 4
    w("\nSTEP 4 - ENTRY")
    for p in (r.plan_a, r.plan_b):
        w(f"  {p.name}  ({'available' if p.available else 'not available'}{', ARMED' if p.armed else ''})")
        for k, (ok, txt) in p.conditions.items():
            w(f"    [{'x' if ok else ' '}] {k}: {txt}")
        if p.available:
            w(f"    entry area {_p(p.zone[0])}-{_p(p.zone[1])}; orders " + ", ".join(f"{e:.5f}" for e in p.entries)
              + f"; average {p.entry:.5f}")
            w(f"    SL {_p(p.sl)}  <- {p.sl_basis}")
            w(f"    TP1 {_p(p.tp1)} <- {p.tp1_basis}  (close {cfg.tp1_close_pct:g}%, SL to breakeven)")
            w(f"    TP2 {_p(p.tp2)} <- {p.tp2_basis}  (close {cfg.tp2_close_pct:g}%)")
            w(f"    TP3 {_p(p.tp3)} <- {p.tp3_basis}")
            if p.tp2 is None:
                w("    RR: no TP2 target beyond the entry (no sell-side liquidity / swing) -> trade skipped")
            if p.tp2 is not None and p.sl is not None:
                w(f"    RR = |Entry-TP2| / |SL-Entry| = {pp(abs(p.entry - p.tp2)):.1f} / {pp(abs(p.sl - p.entry)):.1f}"
                  f" = {p.rr_tp2:.2f}  (need >= {cfg.min_rr:g})")
            if p.cancelled:
                w("    CANCELLED: H1 closed beyond the zone")
            if p.note:
                w(f"    note: {p.note}")
    trg = r.plan_a.triggers
    w("  Triggers (last closed M15/M5 bars): " + ("; ".join(f"{t.tf} {t.time} {t.name}" for t in trg) or "none"))
    w(f"  >> Step 4 {'PASS' if r.steps['4'].passed else 'FAIL'}: {r.steps['4'].summary}")

    # ---------------- Step 5
    w("\nSTEP 5 - SIZING AND ACCOUNT GUARD")
    if r.lots:
        lt = r.lots
        w(f"  Lots = Equity x Risk% / (SL pips x pip value) = {r.guard.equity_now:.2f} x {cfg.risk_pct:g}% / "
          f"({lt.sl_pips:.1f} x {lt.pip_value:.4f}) = {lt.risk_money:.2f} / {lt.sl_pips * lt.pip_value:.4f}"
          f" = {lt.raw:.4f} -> {lt.lots:.2f} lots (risk {lt.actual_risk_money:.2f})")
        if lt.note:
            w(f"  note: {lt.note}")
    if r.guard:
        g = r.guard
        w(f"  Guard: simulate price -> new SL {g.sim_price:.5f}")
        for ln in g.lines:
            w(f"    {ln.ref:<10} {ln.detail:<52} dP/L {ln.pnl_change:+9.2f}  margin {ln.margin_after:8.2f}")
        w(f"    projected equity = {g.equity_now:.2f} {g.projected_equity - g.equity_now:+.2f} = {g.projected_equity:.2f}")
        w(f"    projected margin level = {g.projected_equity:.2f} / {g.projected_margin:.2f} x 100 = {g.projected_ml:.0f}%"
          f"  (floor {g.ml_floor:.0f}%)")
        w(f"    open risk = {g.open_risk_money:.2f} = {g.open_risk_pct:.2f}% of equity (max {cfg.max_open_risk_pct:g}%)")
        if g.stopout_price is not None:
            w(f"    existing book stop-out price (Eq0 + k(x-x0) = SO% x Margin) = {g.stopout_price:.5f}")
        w(f"    result: {'PASS' if g.passed else 'BLOCK'}" + ("" if g.passed else " - " + "; ".join(g.reasons)))
    w(f"  >> Step 5 {'PASS' if r.steps['5'].passed else 'FAIL'}: {r.steps['5'].summary}")
    w("\n" + "-" * 78)
    w(f"VERDICT: {r.verdict}")
    w("-" * 78)
    return "\n".join(L)
