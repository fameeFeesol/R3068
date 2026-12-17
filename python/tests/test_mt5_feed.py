"""End-to-end check of the MetaTrader5-API wiring with a fake MetaTrader5 module
(same attribute names / call signatures as the real package)."""
import importlib
import sys
import types
from collections import namedtuple

import numpy as np
import pytest

from test_sop import synthetic_md


def make_fake_mt5(md):
    m = types.ModuleType("MetaTrader5")
    for i, name in enumerate(["TIMEFRAME_W1", "TIMEFRAME_D1", "TIMEFRAME_H4", "TIMEFRAME_H1",
                              "TIMEFRAME_M15", "TIMEFRAME_M5"]):
        setattr(m, name, i)
    tfs = ["W1", "D1", "H4", "H1", "M15", "M5"]
    m.ORDER_TYPE_BUY, m.ORDER_TYPE_SELL = 0, 1
    m.ORDER_TYPE_BUY_LIMIT, m.ORDER_TYPE_SELL_LIMIT, m.ORDER_TYPE_BUY_STOP = 2, 3, 4
    m.ORDER_TYPE_SELL_STOP, m.ORDER_TYPE_BUY_STOP_LIMIT = 5, 6
    m.POSITION_TYPE_BUY, m.POSITION_TYPE_SELL = 0, 1
    m.ACCOUNT_STOPOUT_MODE_PERCENT = 0
    dtype = [("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"), ("close", "<f8"),
             ("tick_volume", "<u8"), ("spread", "<i4"), ("real_volume", "<u8")]

    def copy_rates_from_pos(sym, tf, start, count):
        df = md.bars[tfs[tf]]
        df = df.iloc[max(0, len(df) - count):]           # the fake already holds closed bars only
        a = np.zeros(len(df), dtype=dtype)
        a["time"] = df.time.astype("int64") // 10 ** 9
        for k in ("open", "high", "low", "close"):
            a[k] = df[k]
        a["tick_volume"] = df.tick_volume
        return a

    Tick = namedtuple("Tick", "time bid ask")
    SI = namedtuple("SI", "name digits point trade_tick_size trade_tick_value trade_contract_size "
                          "volume_min volume_max volume_step")
    AI = namedtuple("AI", "equity balance margin margin_so_so margin_so_mode currency leverage")
    Pos = namedtuple("Pos", "ticket type volume price_open sl tp symbol")
    m.calls = []
    m.initialize = lambda **kw: True
    m.shutdown = lambda: None
    m.last_error = lambda: (0, "ok")
    m.symbol_select = lambda s, f: True
    m.symbol_info_tick = lambda s: Tick(1_766_000_000, md.bid, md.ask)
    m.symbol_info = lambda s: SI(s, 5, 1e-5, 1e-5, 0.01, 1000.0, 0.01, 100.0, 0.01)
    m.account_info = lambda: AI(250.0, 260.0, 21.4, 20.0, 0, "USD", 1000)
    m.positions_get = lambda: [Pos(7, 1, 20.0, 1.06942, 0.0, 0.0, "EURUSDmicro")]
    m.orders_get = lambda: []
    m.order_calc_margin = lambda a, s, v, p: v * 1000 * p / 1000
    m.order_calc_profit = lambda a, s, v, po, pc: (pc - po) * (1 if a == 0 else -1) / 1e-5 * 0.01 * v
    m.copy_rates_from_pos = copy_rates_from_pos
    return m


@pytest.fixture
def fake_mt5(monkeypatch):
    md = synthetic_md(21)
    fake = make_fake_mt5(md)
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake)
    import swsmc.feeds.mt5_feed as feed
    importlib.reload(feed)
    yield feed, md
    importlib.reload(feed)


def test_feed_maps_api_fields(fake_mt5):
    feed, md = fake_mt5
    from swsmc.config import SOPConfig
    cfg = SOPConfig()
    feed.connect()
    got = feed.market_data(cfg)
    assert set(got.bars) == {"W1", "D1", "H4", "H1", "M15", "M5"}
    assert len(got.bars["H4"]) == min(cfg.bars_h4, len(md.bars["H4"]))
    assert list(got.bars["H1"].columns) == ["time", "open", "high", "low", "close", "tick_volume"]
    spec = feed.symbol_spec(cfg)
    assert spec.pip_value_per_lot(cfg.pip) == pytest.approx(0.10)
    acc = feed.account()
    assert acc.stopout_is_percent and acc.stopout_level == 20.0
    pos = feed.positions(cfg)
    assert pos[0].direction == -1 and pos[0].sl == 0.0 and pos[0].risk_money is None


def test_run_live_once(fake_mt5, tmp_path, monkeypatch, capsys):
    feed, md = fake_mt5
    import run_live
    importlib.reload(run_live)
    out = tmp_path / "state.json"
    monkeypatch.setattr(sys, "argv", ["run_live.py", "--once", "--json", str(out)])
    run_live.main()
    txt = capsys.readouterr().out
    assert "VERDICT" in txt and out.exists()
    import json
    st = json.loads(out.read_text())
    assert set(st["steps"]) == {"1", "2", "3", "4", "5"}
    # the 20-lot short without SL must block any new trade the moment a plan exists
    if st["guard"] is not None:
        assert st["guard"]["pass"] is False
