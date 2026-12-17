"""MetaTrader 5 API feed (pip install MetaTrader5; Windows, terminal running & logged in).

Pulls CLOSED bars for every SOP timeframe plus the account / symbol / position
snapshot the Step 5 guard needs.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from ..config import SOPConfig
from ..risk import Account, PendingOrder, Position, SymbolSpec
from ..sop import MarketData

try:
    import MetaTrader5 as mt5
except ImportError:  # the engine still works offline without the package
    mt5 = None

TF_MAP = {"W1": "TIMEFRAME_W1", "D1": "TIMEFRAME_D1", "H4": "TIMEFRAME_H4",
          "H1": "TIMEFRAME_H1", "M15": "TIMEFRAME_M15", "M5": "TIMEFRAME_M5"}


def connect(path: Optional[str] = None, login: Optional[int] = None, password: Optional[str] = None,
            server: Optional[str] = None) -> None:
    if mt5 is None:
        raise RuntimeError("MetaTrader5 package not installed: pip install MetaTrader5")
    kw = {k: v for k, v in dict(path=path, login=login, password=password, server=server).items() if v}
    if not mt5.initialize(**kw):
        raise RuntimeError(f"mt5.initialize() failed: {mt5.last_error()}")


def shutdown():
    if mt5 is not None:
        mt5.shutdown()


def _rates(symbol: str, tf: str, count: int) -> pd.DataFrame:
    # start_pos=1 skips the forming bar: the SOP reads closed candles only
    r = mt5.copy_rates_from_pos(symbol, getattr(mt5, TF_MAP[tf]), 1, count)
    if r is None or len(r) == 0:
        raise RuntimeError(f"no {tf} rates for {symbol}: {mt5.last_error()}")
    df = pd.DataFrame(r)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df[["time", "open", "high", "low", "close", "tick_volume"]]


def market_data(cfg: SOPConfig) -> MarketData:
    sym = cfg.symbol
    if not mt5.symbol_select(sym, True):
        raise RuntimeError(f"symbol {sym} not available: {mt5.last_error()}")
    counts = {"W1": cfg.bars_w1, "D1": cfg.bars_d1, "H4": cfg.bars_h4, "H1": cfg.bars_h1,
              "M15": cfg.bars_m15, "M5": cfg.bars_m5}
    bars = {tf: _rates(sym, tf, n) for tf, n in counts.items()}
    tick = mt5.symbol_info_tick(sym)
    return MarketData(bars, tick.bid, tick.ask, pd.to_datetime(tick.time, unit="s"))


def symbol_spec(cfg: SOPConfig) -> SymbolSpec:
    si = mt5.symbol_info(cfg.symbol)
    ai = mt5.account_info()
    tick = mt5.symbol_info_tick(cfg.symbol)
    m1 = mt5.order_calc_margin(mt5.ORDER_TYPE_SELL, cfg.symbol, 1.0, tick.bid) or 0.0
    return SymbolSpec(name=si.name, digits=si.digits, point=si.point, tick_size=si.trade_tick_size,
                      tick_value=si.trade_tick_value, contract_size=si.trade_contract_size,
                      volume_min=si.volume_min, volume_max=si.volume_max, volume_step=si.volume_step,
                      margin_per_lot=m1, leverage=float(ai.leverage))


def account() -> Account:
    ai = mt5.account_info()
    return Account(equity=ai.equity, balance=ai.balance, margin=ai.margin, stopout_level=ai.margin_so_so,
                   stopout_is_percent=(ai.margin_so_mode == mt5.ACCOUNT_STOPOUT_MODE_PERCENT),
                   currency=ai.currency)


def positions(cfg: SOPConfig):
    out = []
    for p in mt5.positions_get() or []:
        d = 1 if p.type == mt5.POSITION_TYPE_BUY else -1
        risk = None
        if p.sl:
            cur = mt5.symbol_info_tick(p.symbol)
            px = cur.bid if d == 1 else cur.ask
            pl = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY if d == 1 else mt5.ORDER_TYPE_SELL,
                                       p.symbol, p.volume, px, p.sl)
            risk = max(-(pl or 0.0), 0.0)
        out.append(Position(p.ticket, d, p.volume, p.price_open, p.sl, p.tp, p.symbol, risk))
    return out


def pending_orders(cfg: SOPConfig):
    buy_types = {mt5.ORDER_TYPE_BUY_LIMIT, mt5.ORDER_TYPE_BUY_STOP, mt5.ORDER_TYPE_BUY_STOP_LIMIT}
    out = []
    for o in mt5.orders_get() or []:
        d = 1 if o.type in buy_types else -1
        out.append(PendingOrder(o.ticket, d, o.volume_current, o.price_open, o.sl, o.tp, o.symbol))
    return out
