# StructureWave-SMC: an MT5 indicator for the EURUSD Structure-Wave-SMC SOP

This repository implements the SOP *EURUSD Structure-Wave-SMC Trading Method* (Rev 0) twice, with the same algorithm in both:

| Path | What it is | Where it runs |
|---|---|---|
| `mt5/Indicators/StructureWave_SMC.mq5` | the **MT5 indicator**: draws zones, Elliott count, OTE, SL/TP and a checklist panel; exposes results to EAs | inside MetaTrader 5 |
| `python/swsmc/` | the same engine in Python, unit-tested | anywhere |
| `python/run_live.py` | runs the engine against your terminal **through the MetaTrader5 Python API** | Windows PC with MT5 open |
| `docs/CALCULATIONS.md` | every formula with worked numbers | — |

Both tools are **read-only**. They never send, modify or close orders.

![H4 illustration](docs/sop_eurusd_h4_2026-12-03.png)

## What it does (one pass per new M5 bar)

1. **Trend.** W1, D1, H4 and H1 market structure comes from 1.5 × ATR ZigZag swings, with BOS and CHoCH. The bias is set only when D1 and H4 agree. The H4 Elliott count is tested against rules R0–R3 and gives an invalidation price, the wave-iv zone and the wave-v targets.
2. **Support and resistance.** Levels come from SnD bases, SBR/RBS, trendlines, Fibonacci, Elliott levels and 00/50 round numbers. Levels within 8 pips are clustered and scored by the number of methods, up to 6. Zones scoring 4 or more are key zones.
3. **Momentum.** A weighted scorecard (H4 weight 2, H1 weight 1) counts big candles, traps, leg speed, range breakouts, Wyckoff, FVGs, the order block and premium/discount. It outputs Seller% and Buyer%, and 60 % or more is needed in the bias direction.
4. **Entry.** Plan A arms on five conditions: OTE, key zone, premium, Elliott invalidation and liquidity sweep. Plan B is the H1 breakdown and retest. The trigger comes from M5/M15: engulfing, upthrust/spring or CHoCH. The step also sets SL, TP1–TP3 and RR (2.0 or more), and checks spread and cancellation.
5. **Risk.** Lots = Equity × Risk% / (SL pips × pip value). The **account guard** simulates price at the new SL with every open position and order on the symbol. It returns **BLOCK** when the margin level would fall below 3 × stop-out, open risk would exceed 6 %, or any position has no SL.

The verdict is one of `NO TRADE - Step n …`, `WAIT …`, `ARMED SELL/BUY - wait for trigger …` or `SELL/BUY x lots @ entry SL TP2 RR`.

## Install the MT5 indicator

1. In MT5 choose **File → Open Data Folder** and copy `StructureWave_SMC.mq5` to `MQL5/Indicators/`.
2. Open it in **MetaEditor** and press **Compile** (F7). It has no external includes.
3. Attach it to an **EURUSDmicro** chart. M5 to H1 charts work best.
4. On first load MT5 may need a few seconds to download W1, D1, H4, H1, M15 and M5 history. The indicator retries every 5 s until the data is there.

Every SOP threshold is an input, grouped as *Section 2 definitions*, *Step 3*, *Step 4*, *Step 5* and *Display*. Hover a zone rectangle to see which methods built it.

### Use it from an EA (`iCustom`)

```mql5
int h = iCustom(_Symbol, PERIOD_CURRENT, "StructureWave_SMC");
double v[1];
CopyBuffer(h, 5, 0, 1, v);   // state: 0 none, 1 ARMED, 2 TRADE
```

| Buffer | Value at bar 0 | Buffer | Value at bar 0 |
|---|---|---|---|
| 0 | sell signal (arrow price) | 7 | entry zone high |
| 1 | buy signal | 8 | SL |
| 2 | bias −1 / 0 / +1 | 9 | TP1 |
| 3 | Seller % | 10 | TP2 |
| 4 | Buyer % | 11 | TP3 |
| 5 | state 0 / 1 / 2 | 12 | lots |
| 6 | entry zone low | 13 | guard 1 pass / 0 block |

## Run the Python engine through the MT5 API

```bash
pip install MetaTrader5 pandas numpy matplotlib
cd python
python run_live.py --symbol EURUSDmicro --once --plot sop.png   # one snapshot + chart
python run_live.py --symbol EURUSDmicro                         # loop: re-run on each new M5 bar
```

Each run prints the full step-by-step report (the format of [`docs/sample_report_2026-12-03.txt`](docs/sample_report_2026-12-03.txt)), writes `sop_state.json` for logging or dashboards, and beeps on `ARMED` or a trade verdict. Pass `--login/--password/--server` if the terminal is not already logged in.

## Verification

* `cd python && python -m pytest` runs 18 tests. They cover ATR, ZigZag, structure, the Section 9 Elliott count (ii = 66.7 %, invalidation 1.0754), the trendline formula, clustering, lot size (0.54) and the Section 9 guard (−$144.00 on the 20-lot short, stop-out 1.0761, BLOCK). They also run the full pipeline on synthetic data, and run `run_live.py` end to end against a fake `MetaTrader5` module that has the real package's field names.
* The MQL5 file was checked by translating it to C++ against a stub of the MT5 API and compiling with `g++ -fsyntax-only -Wall -Wextra`: 0 errors and 0 warnings. Deliberately injected typos were caught. **It has not been compiled in MetaEditor yet, so compile it there first.**
* The engine was replayed hourly on real EURUSD data (Dukascopy) for November 2026, 504 snapshots, with 0 errors.
