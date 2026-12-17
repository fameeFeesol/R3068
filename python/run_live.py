"""Run the SOP against a live MT5 terminal through the MetaTrader5 Python API.

    pip install MetaTrader5 pandas numpy matplotlib
    python run_live.py --symbol EURUSDmicro               # loop, re-run on each new M5 bar
    python run_live.py --once --plot sop.png              # single snapshot + chart

The terminal must be running and logged in (or pass --login/--password/--server).
This script only READS data; it never sends orders.
"""
import argparse
import json
import time
from datetime import datetime

from swsmc.config import SOPConfig
from swsmc.feeds import mt5_feed as F
from swsmc.report import render
from swsmc.sop import run_sop


def snapshot(cfg: SOPConfig):
    md = F.market_data(cfg)
    return run_sop(md, cfg, F.account(), F.symbol_spec(cfg), F.positions(cfg), F.pending_orders(cfg))


def summary(r) -> dict:
    p = r.chosen
    return {
        "time": str(r.md.time), "bid": r.md.bid, "ask": r.md.ask, "bias": r.bias,
        "elliott": r.elliott.state, "invalidation": r.elliott.invalidation,
        "seller_pct": round(r.score.seller_pct, 1), "buyer_pct": round(r.score.buyer_pct, 1),
        "key_resistance": [(z.name, z.lo, z.hi, z.score) for z in r.key_res],
        "key_support": [(z.name, z.lo, z.hi, z.score) for z in r.key_sup],
        "plan": None if p is None else {
            "name": p.name, "armed": p.armed, "zone": p.zone, "entry": p.entry, "sl": p.sl,
            "tp1": p.tp1, "tp2": p.tp2, "tp3": p.tp3, "rr_tp2": p.rr_tp2,
            "triggers": [f"{t.tf} {t.name}" for t in p.triggers]},
        "lots": None if r.lots is None else r.lots.lots,
        "guard": None if r.guard is None else {"pass": r.guard.passed, "reasons": r.guard.reasons},
        "steps": {k: [v.passed, v.summary] for k, v in r.steps.items()},
        "verdict": r.verdict,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="EURUSDmicro")
    ap.add_argument("--risk", type=float, default=2.0, help="risk %% of equity per trade")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--plot", default="", help="save an H4 illustration PNG here")
    ap.add_argument("--json", default="sop_state.json", help="write the latest summary here")
    ap.add_argument("--poll", type=float, default=5.0, help="seconds between new-bar checks")
    ap.add_argument("--path"), ap.add_argument("--login", type=int)
    ap.add_argument("--password"), ap.add_argument("--server")
    a = ap.parse_args()

    cfg = SOPConfig(symbol=a.symbol, risk_pct=a.risk)
    F.connect(a.path, a.login, a.password, a.server)
    last_bar = None
    try:
        while True:
            m5 = F.mt5.copy_rates_from_pos(cfg.symbol, F.mt5.TIMEFRAME_M5, 1, 1)
            bar_time = int(m5[0]["time"]) if m5 is not None and len(m5) else None
            if bar_time != last_bar:
                last_bar = bar_time
                r = snapshot(cfg)
                print(render(r), flush=True)
                with open(a.json, "w") as f:
                    json.dump(summary(r), f, indent=2, default=float)
                if a.plot:
                    from swsmc.plot import plot
                    plot(r, a.plot)
                if r.verdict.startswith(("SELL", "BUY", "ARMED")):
                    print(f"\a[{datetime.now():%H:%M:%S}] {r.verdict}", flush=True)
            if a.once:
                break
            time.sleep(a.poll)
    finally:
        F.shutdown()


if __name__ == "__main__":
    main()
