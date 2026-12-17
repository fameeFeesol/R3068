# StructureWave-SMC indicator: calculation reference

This file holds every formula the indicator uses, each worked with real numbers. The worked case is EURUSD on 3 Dec 2026 02:00 server time (UTC+2). The bars are Dukascopy BID candles, with the bid at 1.08429, the ask at 1.08445 and a 1.6-pip spread. The full machine output is in [`sample_report_2026-12-03.txt`](sample_report_2026-12-03.txt) and the chart is in [`sop_eurusd_h4_2026-12-03.png`](sop_eurusd_h4_2026-12-03.png).

`pip = 0.0001` (10 points on a 5-digit quote). The indicator reads **closed bars only**: `CopyRates(..., start_pos = 1, ...)`.

```
            +---------+     +-----------+     +-----------+     +---------+     +-------------+
 W1 D1 H4 ->| STEP 1  |---->|  STEP 2   |---->|  STEP 3   |---->| STEP 4  |---->|   STEP 5    |
 H1 M15 M5  | trend + |bias | S/R zones |zones| Seller% / |ctrl | Plan A/B|plan | lots + guard|
            | Elliott |     | (score)   |     | Buyer%    |     | SL TP RR|     | (veto)      |
            +---------+     +-----------+     +-----------+     +---------+     +-------------+
              FAIL -> NO TRADE   FAIL -> NO TRADE  FAIL -> NO TRADE  not armed -> WAIT   BLOCK overrides all
```

---

## Step 1: Trend

### 1.1 ATR(14)

The ATR is the simple average of the true range, which matches MT5's `iATR`.

$$TR_t=\max(H_t-L_t,\;|H_t-C_{t-1}|,\;|L_t-C_{t-1}|),\qquad ATR_t=\frac1{14}\sum_{k=t-13}^{t}TR_k$$

Values on 3 Dec: W1 126.7 pips, D1 60.2, H4 21.8, H1 11.8.

### 1.2 Swing points (ZigZag, 1.5 × ATR reversal)

```
 price
   ^        pending high (running max)
   |          *  <-- confirmed as a SWING HIGH only when a later low is
   |         / \        <= high - 1.5 x ATR(bar)
   |   /\   /   \
   |  /  \_/     \___  <- reversal >= 1.5 ATR  => pivot confirmed
   +------------------------------------------------> bars
```

The pivot is the extreme bar. The confirmation bar is the first bar whose reversal from that extreme is at least 1.5 × ATR. For example, an H4 swing needs a reversal of at least 1.5 × 21.8 = 32.7 pips.

### 1.3 Classification and BOS / CHoCH

The SOP defines these terms with *closed* candles:

| Term | Rule used |
|---|---|
| bearish | last two highs: LH, **and** last two lows: LL |
| bullish | HH **and** HL |
| range | anything else, or a CHoCH has printed |
| BOS | newest swing that a later candle **closed** beyond |
| CHoCH level | bearish: last lower high. Bullish: last higher low. A close beyond it sets the timeframe to range, which disables the bias. |

**Running leg rule:** the pending extreme counts as the newest LL or HH once a candle has closed beyond the previous swing. A close beyond the previous swing is the SOP's own BOS definition. Without this rule, a strong one-way leg stays "range" until a 1.5 × ATR bounce confirms the pivot. For example, D1 from 9 to 24 Nov 2026 fell 1.1131 → 1.0881 and stayed unclassified for two weeks. The replay test showed this, and the rule now fixes it.

The worked case gives:

```
D1: highs 1.12513 > 1.09927 (LH)   lows 1.11309 > 1.08810 (LL)  -> bearish, CHoCH 1.09927
H4: highs 1.09890 > 1.09255 (LH)   lows 1.09571 > 1.08637 (LL)  -> bearish, CHoCH 1.09255
Bias = D1 and H4 agree -> SELL
```

### 1.4 Elliott count (H4, last six points P0..P5)

$$\text{Retracement\%} = \frac{|P_2-P_1|}{|P_1-P_0|}\times100$$

The engine tries the latest points in this order: `m = 5` (wave iv running), then 6 (wave v running), then 4 (wave iii running), then 7 (5 waves complete). It keeps the first alignment whose P0 is a high for a sell bias (a low for a buy).

| Rule | Test (sell; mirrored for buy) | 3 Dec |
|---|---|---|
| R0 impulse | P3 < P1 | 1.08637 < 1.09571 ✓ |
| R1 ii < 100 % | \|P2−P1\| / \|P1−P0\| < 1 | 31.9 / 35.6 = **89.6 %** ✓ |
| R2 iii not shortest | iii ≥ i; if iii < i, v is capped at P4 − \|iii\| | 125.3 ≥ 35.6 ✓ |
| R3 iv outside i | P4 < P1 | 1.09255 < 1.09571 ✓ |

The state is **wave v in progress**, and the invalidation is the end of wave i, **1.09571**. Alternation: ii retraced 89.6 %, which is at least 61.8 %, so it was sharp and a sideways iv is expected.

Wave-iv zone (23.6–50 % of iii):

$$P_3+\{0.236,0.5\}(P_2-P_3)=1.08637+\{0.236,0.5\}\times0.01253=\mathbf{1.08933}\ \text{to}\ \mathbf{1.09264}$$

Wave-v targets:

$$v=i:\;P_4-|i|=1.09255-0.00356=\mathbf{1.08899}$$

$$v=0.618\,(P_0\to P_3):\;1.09255-0.618\times0.01290=\mathbf{1.08458}$$

The higher degree uses the D1 count. Wave-1 extensions measured from the end of wave 2 come to 1.618 → 1.10215, 2.0 → 1.09673 and 2.618 → 1.08795.

The unit test reproduces the SOP Section 9 example exactly: i 1.0895→1.0754 (141 pips), ii to 1.0848 = 94/141 = **66.7 %**, iii to 1.0662, state "wave iv", invalidation 1.0754.

---

## Step 2: Confluence zones

### 2.1 Candidate levels (H4, plus D1 for larger levels)

| Method | Construction |
|---|---|
| SnD | **Base**: 1–6 candles each with body ≤ 50 % of its range. **Impulse**: within 3 bars the price moves ≥ 1.5 × ATR(base end) away from the base. A drop-out is supply and a rally-out is demand. The leg-in candle names the pattern (RBD, DBD, DBR, RBR). Proximal is the nearest body edge and distal is the far wick. The zone is **broken** (deleted) when a candle closes beyond distal. Touches count each re-entry. Bases wider than 30 pips are scored as two lines, proximal and distal. |
| SBR / RBS | A swing low closed through becomes resistance, as a band from the swing price to its body. It is dropped once it is closed back through. |
| Trendline | Drawn through the last two swing highs (resistance) or the last two swing lows (support). A 3rd swing within 0.15 × ATR of the line makes it strong. A line already closed through is not scored. |
| Fibonacci | 23.6, 38.2, 50, 61.8 and 78.6 % retracements of the last completed H4 leg and the last completed D1 leg. Also the 1.272 and 1.618 extensions of the last counter-bias (corrective) swing. |
| Elliott | Invalidation, the wave-iv zone, the wave-v targets and the higher-degree extensions. These are only used when the count is valid. |
| Round | Every 00 and 50 level, i.e. multiples of 0.0050, within ±300 pips of price. |

### 2.2 Live trendline value

$$m=\frac{P_{t2}-P_{t1}}{\text{bars between}},\qquad TL_{now}=P_{t2}+m\cdot n$$

H4 resistance on 3 Dec:

$$m=\frac{1.09255-1.09890}{17}=-3.74\ \text{pips/bar}$$

$$TL_{now}=1.09255+(-3.74\times9)\ \text{pips}=\mathbf{1.08919}$$

### 2.3 Cluster and score

The engine sorts every level or band by its lower edge, then makes a single-linkage merge pass. An item joins the current zone if `item.lo − zone.hi ≤ 8 pips`, provided the zone stays no wider than 30 pips. The score is the number of **distinct methods** in the zone, out of a maximum of 6. Zones are named R1, R2… above price and S1, S2… below it, nearest first. A score of 4 or more makes a **key** zone, and 5 or more the **best** reaction area.

Worked R3, which is the Plan A zone:

```
1.08810 ─ D1 SBR (old low 1.08810)            SBR       ┐
1.0887-1.0897 H4 supply RBD (fresh)           SnD       │  gaps all <= 8 pips
1.08919 ─ H4 resistance TL (2.2 above)        Trendline │  -> one zone 1.08810-1.09018 (20.8 p)
1.08899 ─ EW v = i                            Elliott   │
1.09018 ─ H4 61.8 % retr 1.08637->1.09255     Fibonacci ┘  score = 5 methods -> BEST
```

**Step 2 passes** when a key zone exists on the side you would trade from and the nearest opposite key zone is at least 1 × ATR(H4) away. The SOP's "room for the target" is made measurable this way; RR is checked again in Step 4.

---

## Step 3: Momentum scorecard

Each factor votes seller (−1), buyer (+1) or neutral. H4 votes weigh 2 and H1 votes weigh 1.

| Factor | Vote rule |
|---|---|
| structure | the timeframe trend from 1.3 |
| big candles | Over the last 42 H4 or 24 H1 bars, a big candle has a body ≥ 2 × the average body of the 20 previous bars. The vote goes to the side with the larger summed body in pips. |
| trap | a big counter-trend candle whose open is later taken out; it votes with the bias |
| leg speed | speed = pips / bars for the last completed leg and for the current leg; the faster leg's direction wins |
| range breakout | An 8+ H4 or 10+ H1 bar box with high−low ≤ 2.5 × ATR. A close beyond the box by ≥ 0.2 × ATR is a breakout. |
| Wyckoff | Signal sum. A climax at a high (vol ≥ 2 × avg20, range ≥ 1.5 ATR) counts as a seller vote, and at a low as a buyer vote. Exhaustion (3 bars of falling volume making new extremes) counts the same way. Absorption (vol ≥ 1.5 × avg, body ≤ 0.5 × avg) inside a key R zone counts as a seller vote, and inside a key S zone as a buyer vote. An upthrust counts as a seller vote and a spring as a buyer vote. |
| FVG displacement | Count of bearish against bullish fair-value gaps created in the window. |
| order block (H4) | The last opposite candle before the displacement run that made the BOS. It votes in its direction while not invalidated. |
| premium/discount (H4) | price above 50 % of the dealing range votes seller, below votes buyer |

$$\text{Seller\%}=\frac{\sum\text{seller pts}}{\sum\text{seller pts}+\sum\text{buyer pts}}\times100$$

On 3 Dec there were 7 H4 seller votes, one of which is the order block. That gives 7 × 2 = 14, and 4 H1 seller votes × 1 = 4, for **18 seller points**. Buyer points were H4 big candles 2, H4 premium/discount 2, H1 leg speed 1 and H1 Wyckoff 1, for **6**.

$$\text{Seller\%}=\frac{18}{18+6}\times100=\mathbf{75\,\%}\ \ (\ge60\ \Rightarrow\ \text{PASS})$$

---

## Step 4: Entry

### 4.1 Dealing range, EQ and OTE

```
 hi 1.09255 ─────────────────────────── 100 %   (last H4 swing high)
           ▒▒▒▒▒▒▒▒ OTE 79 % 1.09058 ▒▒▒▒▒       sell zone = OTE ∩ key zone
           ▒▒▒▒▒▒▒▒ OTE 62 % 1.08898 ▒▒▒▒▒
 EQ        ─ ─ ─ ─ ─ ─ 1.08785 ─ ─ ─ ─ ─  50 %   premium above / discount below
           price 1.08437  (13 %)
 lo 1.08315 ─────────────────────────── 0 %     (running H4 low: the leg already broke 1.08637)
```

$$EQ=\frac{H+L}2,\qquad OTE_{sell}=[L+0.62R,\;L+0.79R],\qquad R=H-L$$

With R = 1.09255 − 1.08315 = 94.0 pips: EQ = 1.08785, OTE = 1.08315 + 0.62 × 94.0 pips = **1.08898** up to 1.08315 + 0.79 × 94.0 pips = **1.09058**. Price sits at (1.08437 − 1.08315) / 0.00940 = **13 %**, which is discount, so the sell setup must wait for a pullback.

If the leg in progress has already run beyond one end of the last swing pair, that end moves to the running extreme. Here the low moved from 1.08637 to 1.08315. Without this, price would read −32 % and the OTE band would be stale.

### 4.2 Plan A (pullback) arming checklist

| # | Condition | 3 Dec |
|---|---|---|
| 1 | price inside OTE | ✗, price at 13 % |
| 2 | OTE overlaps a key zone (≥ 4) | ✓ R3 (score 5) |
| 3 | premium (price above EQ) | ✗ |
| 4 | price below the Elliott invalidation | ✓ 1.08437 < 1.09571 |
| 5 | buy-side liquidity swept in the last 6 H1 bars (a wick above equal highs or the prior H1 high, then a close back below) | ✗ |

The entry area is the key zone intersected with the OTE band: 1.08898–1.09018. Three limit orders go at 1.08898, 1.08958 and 1.09018, for an average of **1.08958**. The trigger must come on one of the last 3 closed M5 or M15 bars: a bearish engulfing, an upthrust back below the swept level, or an M5/M15 CHoCH (a close below the last higher low). The plan is cancelled when an H1 candle closes above the top of the zone.

**Plan B (breakdown)** needs an H1 close below the last H1 **higher** low, or below a rising H1 trendline. Entry is on a retest within 0.3 × ATR(H1). The stop goes above the last H1 swing high plus the buffer. Plan B is taken only when it is armed and Plan A is not, which means price never reached the A zone.

### 4.3 Stop, targets, RR

$$\text{buffer}=\max(3\ \text{pips},\;0.1\times ATR_{H4})+\text{spread}=\max(3,\;2.18)+1.6=4.6\ \text{pips}$$

$$SL=\text{nearest of (H4 OB distal, last H4 lower high) above the zone}+\text{buffer}=1.09197+0.00046=\mathbf{1.09243}$$

| Target | Rule | 3 Dec |
|---|---|---|
| TP1 (close 50 %, SL to breakeven) | nearest opposing zone (score ≥ 3) or unfilled FVG beyond the zone | 1.08835 (H1 FVG) |
| TP2 (close 30 %) | nearest unswept sell-side liquidity (equal lows within 2 pips), else the H4 swing low | 1.08637 |
| TP3 (rest) | mean of the wave-v projections beyond TP2, else the nearest Fibonacci extension | 1.08458 |

$$RR=\frac{|E-TP2|}{|SL-E|}=\frac{|1.08958-1.08637|}{|1.09243-1.08958|}=\frac{32.1}{28.5}=\mathbf{1.13}<2.0\ \Rightarrow\ \text{skip}$$

For RR ≥ 2 the TP2 level would need to be ≤ 1.08958 − 2 × 28.5 pips = **1.08388**.

---

## Step 5: Sizing and account guard

### 5.1 Lot size

$$\text{Lots}=\frac{\text{Equity}\times\text{Risk\%}}{\text{SL pips}\times\text{pip value per lot}},\qquad \text{pip value}=\text{tick value}\times\frac{\text{pip}}{\text{tick size}}$$

For EURUSDmicro (1 lot = 1,000 units) the pip value is 0.01 × 0.0001 / 0.00001 = **$0.10 per lot**. The result is rounded **down** to the volume step.

* 3 Dec: 106.39 × 2 % / (28.5 × 0.10) = 2.128 / 2.851 = 0.746 → **0.74 lot**, which risks $2.11.
* SOP Section 9: 106.39 × 2 % / (39 × 0.10) = 2.1278 / 3.9 = 0.5456 → **0.54 lot**. The SOP text says 0.55, but its own rule 5A-3 (round down) gives 0.54. The test uses 0.54.

### 5.2 Account guard

The guard moves price from the current quote to the **new order's SL**. On the way it re-values every position and pending order on the symbol and honours each one's own SL and TP: a stop or target hit on the path closes that position there and frees its margin. The new order itself is held until its stop is touched, which is the worst point.

$$Eq_{proj}=Eq_0+\sum\Delta P/L_i,\qquad ML_{proj}=\frac{Eq_{proj}}{Margin_{proj}}\times100$$

The guard **blocks** when any of these is true:

* ML_proj is below 3 × the stop-out level (XM 20 %, so 60 %).
* Total open risk is above 6 % of equity.
* A position or pending order on the symbol has no SL.
* Projected equity is 0 or less.

**Stop-out price of the existing book.** Equity is linear in price, Eq(x) = Eq₀ + k(x − x₀), where k = Σ dir × lots × tick_value / tick_size. Stop-out happens when Eq(x) = SO% × Margin:

$$x_{SO}=x_0+\frac{SO\%\times Margin-Eq_0}{k}$$

SOP Section 9, reproduced in `tests/test_sop.py`: a 20-lot short at 1.06942 with no SL, equity $106.39, leverage 1:1000, margin 20 × 1000 × 1.06942 / 1000 = $21.39, price 1.0710, and a new sell 0.54 @ 1.0743 with SL 1.0782.

| Item | Calculation | Value |
|---|---|---|
| existing short P/L to 1.0782 | −(1.0782 − 1.0710) / 0.00001 × 0.01 × 20 | **−$144.00** |
| new order | −390 points × 0.01 × 0.54 | −$2.11 |
| projected equity | 106.39 − 144.00 − 2.11 | **−$39.72** |
| k | −20 × 0.01 / 0.00001 | −20,000 $/price |
| stop-out price | 1.0710 + (0.20 × 21.39 − 106.39) / (−20,000) | **1.07611** |
| result | no SL on #1; ML −181 % < 60 %; equity ≤ 0 | **BLOCK** |

The book would stop out at 1.0761, which is above the Plan A zone (1.0733–1.0753) and below its SL (1.0782). The new trade's stop can therefore never be reached alive. The SOP quotes "near 1.077"; the formula gives 1.0761 at 1:1000, and the result is a block either way.

---

## Interpretation choices (where the SOP leaves a detail open)

| SOP text | Implementation |
|---|---|
| "ATR 14" | simple mean of TR, as MT5's `iATR` computes it |
| zigzag pivot "after 1.5 × ATR reversal" | ATR is taken at the bar being tested, and highs and lows are used, not closes |
| the latest BOS level | the newest swing closed beyond; a running leg that has closed beyond counts (1.3) |
| Elliott "last six points" | the pending extreme is the last point; alignments are tried in the order iv, v, iii, post-v |
| R2 while v is unknown | pass, but v is capped at \|iii\| when iii < i |
| Fib "last H4 leg" | the last **completed** swing-to-swing leg |
| Fib extension of "the last corrective swing" | the last completed counter-bias leg, projected through its origin |
| "within 8 pips" clustering | single linkage, with zones capped at 30 pips (input) |
| "room for the target" | the nearest opposite key zone is at least 1 × ATR(H4) from price |
| Wyckoff, SMC and other "readings" | translated into seller or buyer votes as in the Step 3 table |
| "prior H1 high" | the last confirmed H1 swing high |
| TP1 "nearest opposing zone" | opposite zones need a score of 3 or more, so an isolated round number does not count |
| guard on other symbols | margin is kept and risk is counted where they have an SL; P/L is held flat |

All thresholds are inputs. They have the same names in `config.py` and in the indicator's input dialog.
