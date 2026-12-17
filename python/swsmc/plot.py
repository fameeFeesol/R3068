"""Chart illustration of one SOP run (matplotlib, no MT5 needed)."""
from __future__ import annotations

import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from .structure import BUY, SELL  # noqa: E402
from .sop import SOPResult  # noqa: E402

UP, DN = "#2e7d32", "#c62828"


def _candles(ax, df, x0):
    for i, r in enumerate(df.itertuples()):
        x = x0 + i
        col = UP if r.close >= r.open else DN
        ax.vlines(x, r.low, r.high, color=col, lw=0.7)
        ax.add_patch(Rectangle((x - 0.35, min(r.open, r.close)), 0.7, max(abs(r.close - r.open), 1e-6),
                               color=col, lw=0))


def plot(r: SOPResult, path: str, bars: int = 140, tf: str = "H4"):
    df = r.md.bars[tf]
    n = len(df)
    s = max(0, n - bars)
    view = df.iloc[s:]
    fig = plt.figure(figsize=(16, 9))
    ax = fig.add_axes([0.04, 0.07, 0.68, 0.86])
    side = fig.add_axes([0.735, 0.07, 0.255, 0.86])
    side.axis("off")
    _candles(ax, view, s)
    right = n + 12
    lo, hi = view.low.min(), view.high.max()
    pad = (hi - lo) * 0.08
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_xlim(s - 1, right)
    cfg = r.cfg

    # zones
    for z in r.levels.zones:
        if z.hi < lo - pad or z.lo > hi + pad or z.score < 3:
            continue
        col = "#d32f2f" if z.mid > r.md.mid else "#1976d2"
        alpha = {3: 0.08, 4: 0.16, 5: 0.26}.get(z.score, 0.32)
        h = max(z.hi - z.lo, 0.6 * cfg.pip)
        ax.add_patch(Rectangle((s, z.lo), right - s, h, color=col, alpha=alpha, lw=0))
        ymid = min(max(z.mid, lo - pad * 0.8), hi + pad * 0.8)
        ax.text(s + 0.5, ymid, f"{z.name} ({z.score})", fontsize=7, ha="left", va="center", color=col,
                weight="bold" if z.score >= cfg.key_zone_score else "normal")

    # dealing range, EQ, OTE
    if r.dr:
        ax.hlines([r.dr.hi, r.dr.lo], s, right, colors="grey", lw=0.8, linestyles=":")
        ax.hlines(r.dr.eq, s, right, colors="black", lw=0.9, linestyles="--")
        ax.text(s + 8, r.dr.eq, " EQ 50%", fontsize=7, va="bottom")
        if r.bias != 0:
            o = r.dr.ote(r.bias, cfg.ote_low, cfg.ote_high)
            ax.add_patch(Rectangle((s, o[0]), right - s, o[1] - o[0], fill=False, hatch="///",
                                   edgecolor="#ff9800", lw=0.6, alpha=0.7))
            ax.text(s + 8, o[1], " OTE 62-79%", fontsize=7, color="#e65100", va="bottom")

    # swings + Elliott
    st = r.structures[tf]
    for sw in st.swings:
        if sw.idx >= s:
            ax.plot(sw.idx, sw.price, marker="v" if sw.kind > 0 else "^", color="black", ms=4)
    ec = r.elliott
    if ec.points and tf == "H4":
        lab = ["0", "i", "ii", "iii", "iv", "v", "a"]
        xs = [p.idx for p in ec.points]
        ys = [p.price for p in ec.points]
        ax.plot(xs, ys, color="#6a1b9a", lw=1.2, alpha=0.8)
        for k, p in enumerate(ec.points):
            ax.annotate(lab[k], (p.idx, p.price), textcoords="offset points",
                        xytext=(0, 8 if p.kind > 0 else -12), ha="center", fontsize=9, color="#6a1b9a",
                        weight="bold")
        if ec.valid and ec.invalidation:
            ax.hlines(ec.invalidation, ec.points[1].idx, right, colors="#6a1b9a", lw=1, linestyles="-.")
            ax.text(ec.points[1].idx, ec.invalidation, " EW invalidation", fontsize=7, color="#6a1b9a",
                    ha="left", va="bottom")

    # trendlines
    for t in r.levels.trendlines:
        ax.plot([t.i1, n], [t.p1, t.at(n)], color="#455a64", lw=0.9, ls="--" if t.broken else "-")

    # OB / FVG
    if r.ob and r.ob.idx >= s:
        ax.add_patch(Rectangle((r.ob.idx - 0.5, r.ob.lo), right - r.ob.idx, r.ob.hi - r.ob.lo,
                               color="#8d6e63", alpha=0.25, lw=0))
        ax.text(r.ob.idx, r.ob.hi, " OB", fontsize=7, color="#5d4037", va="bottom")
    near = sorted([g for g in r.fvg if g.tf == tf and not g.filled and g.idx >= s],
                  key=lambda g: abs((g.lo + g.hi) / 2 - r.md.mid))[:4]
    for g in near:
            ax.add_patch(Rectangle((g.idx - 2, g.lo), right - g.idx + 2, g.hi - g.lo, color="#fbc02d",
                                   alpha=0.25, lw=0))

    # plan
    p = r.chosen
    if p is not None and p.available:
        x1 = n - 1
        ax.add_patch(Rectangle((x1, p.zone[0]), right - x1, max(p.zone[1] - p.zone[0], cfg.pip),
                               color="#ff6f00", alpha=0.45, lw=0))
        for val, name, col in ((p.sl, "SL", DN), (p.tp1, "TP1", UP), (p.tp2, "TP2", UP), (p.tp3, "TP3", UP)):
            if val is not None:
                ax.hlines(val, x1, right, colors=col, lw=1.3)
                ax.text(right - 0.3, val, f"{name} {val:.5f}", fontsize=7, ha="right", va="bottom", color=col)
    ax.axhline(r.md.mid, color="#0d47a1", lw=0.6)
    ticks = list(range(s, n, max(1, (n - s) // 8)))
    ax.set_xticks(ticks)
    ax.set_xticklabels([df.time.iat[i].strftime("%d %b %H:%M") for i in ticks], fontsize=7, rotation=0)
    ax.tick_params(axis="y", labelsize=8)
    ax.grid(alpha=0.15)
    bias = {SELL: "SELL", BUY: "BUY"}.get(r.bias, "NONE")
    ax.set_title(f"{cfg.symbol} {tf} - SOP Structure-Wave-SMC  |  bias {bias}  |  {r.md.time}", fontsize=11)

    # side panel
    lines = [("SOP CHECKLIST", "black", 12, "bold")]
    for k, nm in (("1", "Trend"), ("2", "S/R confluence"), ("3", "Momentum"), ("4", "Entry"), ("5", "Size/guard")):
        stp = r.steps[k]
        lines.append((f"[{'PASS' if stp.passed else 'FAIL'}] Step {k} {nm}", UP if stp.passed else DN, 10, "bold"))
        for ln in textwrap.wrap(stp.summary, 44):
            lines.append(("   " + ln, "#333333", 8, "normal"))
    lines.append(("", "black", 6, "normal"))
    lines.append((f"Seller% {r.score.seller_pct:.0f}   Buyer% {r.score.buyer_pct:.0f}", "black", 11, "bold"))
    for v in r.score.votes:
        c = DN if v.side == SELL else UP if v.side == BUY else "grey"
        lines.append((f"  {v.tf} w{v.weight} {v.factor:<16} {['buyer', 'neutral', 'seller'][1 - v.side] if v.side else 'neutral'}",
                      c, 7.5, "normal"))
    lines.append(("", "black", 6, "normal"))
    lines.append(("VERDICT", "black", 11, "bold"))
    for ln in textwrap.wrap(r.verdict, 42):
        lines.append((ln, "#b71c1c" if "NO TRADE" in r.verdict else "#1b5e20", 9, "bold"))
    y = 1.0
    for txt, col, fs, wt in lines:
        side.text(0, y, txt, fontsize=fs, color=col, weight=wt, family="monospace", va="top")
        y -= fs / 330
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path
