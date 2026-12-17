"""SOP thresholds. Every number in the SOP (Section 2 defaults) is an input here.

Names mirror the MQL5 indicator inputs (StructureWave_SMC.mq5) so both tools
give the same answer for the same bars.
"""
from dataclasses import dataclass


@dataclass
class SOPConfig:
    # --- instrument -------------------------------------------------------
    symbol: str = "EURUSDmicro"
    pip: float = 0.0001               # 1 pip = 0.0001 = 10 points on a 5-digit quote

    # --- Section 2 definitions ---------------------------------------------
    atr_period: int = 14              # ATR(14), SMA of true range (same as MT5 iATR)
    swing_atr_mult: float = 1.5       # ZigZag pivot confirmed after a 1.5 x ATR reversal
    big_body_mult: float = 2.0        # big candle: body >= 2.0 x 20-bar average body
    avg_body_period: int = 20
    base_body_ratio: float = 0.50     # base candle: body <= 50% of its range
    base_max_candles: int = 6         # base = 1-6 candles
    impulse_atr_mult: float = 1.5     # impulse >= 1.5 x ATR within 3 bars
    impulse_bars: int = 3
    range_min_bars_h4: int = 8        # sideways range: 8+ H4 bars ...
    range_min_bars_h1: int = 10       # ... or 10+ H1 bars
    range_atr_mult: float = 2.5       # ... with high-low spread <= 2.5 x ATR
    breakout_atr_mult: float = 0.2    # range breakout: close beyond box by 0.2 x ATR
    liquidity_pips: float = 2.0       # equal highs/lows within 2 pips
    ote_low: float = 0.62             # OTE = 62-79 % retracement of the dealing range
    ote_high: float = 0.79
    cluster_pips: float = 8.0         # confluence: levels within 8 pips form one zone
    max_zone_pips: float = 30.0       # cap so single-linkage chaining cannot build huge zones
    key_zone_score: int = 4           # key zone = score >= 4
    best_zone_score: int = 5          # highest-probability reaction area
    trendline_touch_atr: float = 0.15 # 3rd touch within 0.15 x ATR = strong line
    round_step_pips: float = 50.0     # round numbers end in 00 or 50
    round_span_pips: float = 300.0    # only round levels within +/-300 pips of price

    # --- Step 3 --------------------------------------------------------------
    momentum_bars_h4: int = 42        # ~7 days of H4
    momentum_bars_h1: int = 24
    climax_vol_mult: float = 2.0
    climax_range_atr: float = 1.5
    absorb_vol_mult: float = 1.5
    absorb_body_mult: float = 0.5
    control_pct: float = 60.0         # Seller% or Buyer% must be >= 60
    weight_h4: int = 2
    weight_h1: int = 1

    # --- Step 4 --------------------------------------------------------------
    sweep_lookback_h1: int = 6        # BSL/SSL sweep must be within the last 6 H1 bars
    retest_atr_mult: float = 0.3      # Plan B retest within 0.3 x ATR(H1)
    sl_buffer_pips: float = 3.0       # buffer = max(3 pips, 0.1 x ATR H4) + spread
    sl_buffer_atr: float = 0.1
    min_rr: float = 2.0               # RR to TP2 >= 2.0
    max_spread_pips: float = 2.0
    trigger_lookback: int = 3         # trigger must be on one of the last 3 closed M5/M15 bars

    # --- Step 5 --------------------------------------------------------------
    risk_pct: float = 2.0             # 2 % of equity per trade
    max_open_risk_pct: float = 6.0    # total open risk <= 6 %
    stopout_mult: float = 3.0         # projected margin level >= 3 x stop-out level
    tp1_close_pct: float = 50.0
    tp2_close_pct: float = 30.0

    # --- data depth ----------------------------------------------------------
    bars_w1: int = 150
    bars_d1: int = 400
    bars_h4: int = 600
    bars_h1: int = 600
    bars_m15: int = 300
    bars_m5: int = 300

    def pips(self, price_diff: float) -> float:
        return price_diff / self.pip
