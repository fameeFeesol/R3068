"""Offline feed from Dukascopy .bi5 candle files (used here to validate the engine
on real EURUSD bars when no MT5 terminal is reachable).

Record = 24 bytes big-endian: uint32 seconds offset, open, close, low, high (x 1e5), float32 volume.
Dukascopy is UTC; bars are shifted to UTC+2 so D1/W1 roll at 17:00 New York like XM servers.
"""
from __future__ import annotations

import lzma
import os
import re
import struct
from datetime import datetime, timedelta

import pandas as pd

from ..sop import MarketData

SERVER_SHIFT = timedelta(hours=2)


def _read(path: str, base: datetime) -> list:
    raw = open(path, "rb").read()
    if not raw:
        return []
    try:
        b = lzma.decompress(raw)
    except lzma.LZMAError:          # truncated download / rate-limit body
        return []
    rows = []
    for i in range(0, len(b) - 23, 24):
        t, o, c, lo, hi, v = struct.unpack(">5If", b[i:i + 24])
        rows.append((base + timedelta(seconds=t), o / 1e5, hi / 1e5, lo / 1e5, c / 1e5, v))
    return rows


def load_dir(folder: str, since: str = "2000-01"):
    """Return (H1 frame, M1 frame) from files named like 2026_10_BID_candles_hour_1.bi5.
    Hour files older than `since` (YYYY-MM, calendar month) are ignored."""
    h1, m1 = [], []
    for f in sorted(os.listdir(folder)):
        mm = re.match(r"(\d{4})_(\d{2})_", f)
        if mm and f"{mm[1]}-{int(mm[2]) + 1:02d}" < since:
            continue
        p = os.path.join(folder, f)
        m = re.match(r"(\d{4})_(\d{2})_BID_candles_hour_1\.bi5$", f)
        if m:
            h1 += _read(p, datetime(int(m[1]), int(m[2]) + 1, 1))
            continue
        m = re.match(r"(\d{4})_(\d{2})_(\d{2})_BID_candles_min_1\.bi5$", f)
        if m:
            m1 += _read(p, datetime(int(m[1]), int(m[2]) + 1, int(m[3])))
    cols = ["time", "open", "high", "low", "close", "tick_volume"]
    H1 = pd.DataFrame(h1, columns=cols)
    M1 = pd.DataFrame(m1, columns=cols)
    for df in (H1, M1):
        if len(df):
            df["time"] = df["time"] + SERVER_SHIFT
            # flat weekend bars carry no information
            df.drop(df[(df.high == df.low) & (df.tick_volume == 0)].index, inplace=True)
            df.sort_values("time", inplace=True)
            df.reset_index(drop=True, inplace=True)
    return H1, M1


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "tick_volume": "sum"}
    kw = {"label": "left", "closed": "left"}
    if rule == "W1":
        out = df.resample("W-MON", on="time", **kw).agg(agg)   # bins [Mon 00:00, next Mon) server time
    else:
        out = df.resample({"D1": "1D", "H4": "4h", "H1": "1h", "M15": "15min", "M5": "5min"}[rule],
                          on="time", **kw).agg(agg)
    out = out.dropna().reset_index()
    return out[["time", "open", "high", "low", "close", "tick_volume"]]


def snapshot(H1: pd.DataFrame, M1: pd.DataFrame, at: pd.Timestamp, spread_pips: float = 1.6,
             pip: float = 0.0001) -> MarketData:
    """Closed bars strictly before `at` for every TF (H1 history + M1 detail spliced)."""
    m1 = M1[M1.time < at]
    h1_hist = H1[H1.time < (m1.time.min() if len(m1) else at)]
    h1_tail = resample(m1, "H1") if len(m1) else h1_hist.iloc[:0]
    base = pd.concat([h1_hist, h1_tail], ignore_index=True)
    base = base[base.time + pd.Timedelta(hours=1) <= at]          # only fully closed H1 bars
    bars = {"H1": base.reset_index(drop=True)}
    for tf, hrs in (("H4", 4), ("D1", 24)):
        r = resample(base, tf)
        bars[tf] = r[r.time + pd.Timedelta(hours=hrs) <= at].reset_index(drop=True)
    w = resample(base, "W1")
    bars["W1"] = w[w.time + pd.Timedelta(days=7) <= at].reset_index(drop=True)
    for tf, mins in (("M15", 15), ("M5", 5)):
        r = resample(m1, tf) if len(m1) else base.iloc[:0]
        bars[tf] = r[r.time + pd.Timedelta(minutes=mins) <= at].reset_index(drop=True)
    last = float(m1.close.iat[-1]) if len(m1) else float(base.close.iat[-1])
    half = spread_pips * pip / 2
    return MarketData(bars, round(last - half, 5), round(last + half, 5), at)
