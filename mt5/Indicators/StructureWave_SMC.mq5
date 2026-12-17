//+------------------------------------------------------------------+
//|                                          StructureWave_SMC.mq5   |
//|  SOP - EURUSD Structure-Wave-SMC Trading Method (Rev 0)          |
//|                                                                  |
//|  Step 1  Trend: W1/D1/H4/H1 market structure + H4 Elliott count  |
//|  Step 2  S/R by confluence (SnD, SBR, trendline, Fib, EW, round) |
//|  Step 3  Momentum scorecard -> Seller% / Buyer%                  |
//|  Step 4  Entry: Plan A (pullback) / Plan B (breakdown), SL, TPs  |
//|  Step 5  Lot size + account guard (blocks everything)            |
//|                                                                  |
//|  Reads CLOSED bars only; recalculates on every new M5 bar.       |
//|  Never sends orders.  Same algorithm as python/swsmc (tested).   |
//|                                                                  |
//|  iCustom buffers (value on bar 0):                               |
//|   0 sell signal  1 buy signal  2 bias(-1/0/1)  3 Seller%         |
//|   4 Buyer%  5 state(0 none,1 armed,2 trade)  6 entry lo          |
//|   7 entry hi  8 SL  9 TP1  10 TP2  11 TP3  12 lots  13 guard     |
//+------------------------------------------------------------------+
#property copyright   "SOP Structure-Wave-SMC"
#property version     "1.00"
#property description "SOP Structure-Wave-SMC: trend, confluence zones, momentum scorecard, entry plan and account guard"
#property indicator_chart_window
#property indicator_buffers 14
#property indicator_plots   14
#property indicator_type1   DRAW_ARROW
#property indicator_color1  clrRed
#property indicator_width1  2
#property indicator_label1  "SOP sell"
#property indicator_type2   DRAW_ARROW
#property indicator_color2  clrLime
#property indicator_width2  2
#property indicator_label2  "SOP buy"

//--- inputs -----------------------------------------------------------
input group "Section 2 definitions"
input int    InpATRPeriod      = 14;     // ATR period
input double InpSwingATR       = 1.5;    // swing = reversal of N x ATR
input double InpBigBody        = 2.0;    // big candle: body >= N x avg body(20)
input double InpBaseBodyRatio  = 0.50;   // base candle: body <= ratio x range
input int    InpBaseMax        = 6;      // base: max candles
input double InpImpulseATR     = 1.5;    // impulse >= N x ATR ...
input int    InpImpulseBars    = 3;      // ... within N bars
input double InpRangeATR       = 2.5;    // sideways: spread <= N x ATR
input double InpBreakoutATR    = 0.2;    // range breakout: close beyond box by N x ATR
input double InpLiqPips        = 2.0;    // equal highs/lows within N pips
input double InpOTELow         = 0.62;   // OTE lower bound
input double InpOTEHigh        = 0.79;   // OTE upper bound
input double InpClusterPips    = 8.0;    // confluence cluster distance (pips)
input double InpMaxZonePips    = 30.0;   // max zone width (pips)
input int    InpKeyScore       = 4;      // key zone score
input double InpTLTouchATR     = 0.15;   // trendline 3rd touch tolerance x ATR
input double InpRoundStepPips  = 50.0;   // round numbers (00 / 50)
input double InpRoundSpanPips  = 300.0;  // only levels within +/- N pips
input group "Step 3 momentum"
input int    InpMomBarsH4      = 42;     // H4 bars for momentum (~7 days)
input int    InpMomBarsH1      = 24;     // H1 bars for momentum
input double InpControlPct     = 60.0;   // Seller% / Buyer% needed
input group "Step 4 entry"
input int    InpSweepBarsH1    = 6;      // liquidity sweep within last N H1 bars
input double InpRetestATR      = 0.3;    // Plan B retest tolerance x ATR(H1)
input double InpSLBufferPips   = 3.0;    // SL buffer = max(N pips, k x ATR H4) + spread
input double InpSLBufferATR    = 0.1;    // SL buffer ATR factor
input double InpMinRR          = 2.0;    // minimum RR to TP2
input double InpMaxSpreadPips  = 2.0;    // spread filter (pips)
input int    InpTriggerBars    = 3;      // trigger on last N closed M5/M15 bars
input group "Step 5 risk"
input double InpRiskPct        = 2.0;    // risk % of equity per trade
input double InpMaxOpenRiskPct = 6.0;    // max total open risk %
input double InpStopoutMult    = 3.0;    // projected margin level >= N x stop-out
input group "Display"
input double InpPipSize        = 0.0;    // pip size (0 = auto: 10 points on 5/3 digits)
input int    InpZoneMinScore   = 3;      // draw zones with score >= N
input int    InpHistoryBarsH4  = 120;    // zones start N H4 bars back
input int    InpFutureBarsH4   = 12;     // extend drawings N H4 bars to the right
input bool   InpShowPanel      = true;   // show the SOP checklist panel
input bool   InpAlerts         = true;   // alert when ARMED / TRADE
input int    InpPanelX         = 10;     // panel x offset
input int    InpPanelY         = 20;     // panel y offset

//--- constants ---------------------------------------------------------
#define PFX     "SWSMC_"
#define M_SND   0
#define M_SBR   1
#define M_TL    2
#define M_FIB   3
#define M_EW    4
#define M_ROUND 5

//--- structures --------------------------------------------------------
struct Swing  { int idx; double price; int kind; int conf; };
struct Level  { int method; double lo; double hi; string label; };
struct Zone   { double lo; double hi; int mask; int nitems; string name; string items; };
struct SnDZ   { int kind; string pattern; string tf; int start; int end; double prox; double dist; int status; int touches; };
struct TLine  { int kind; int i1; double p1; int i2; double p2; double slope; double now; int touches; bool strong; bool broken; };
struct Vote   { string factor; string tf; int w; int side; string detail; };
struct FVGz   { string tf; int idx; int dir; double lo; double hi; bool filled; };
struct Liq    { int kind; string tf; double price; int idx; bool swept; };
struct BoxR   { bool ok; int start; int end; double lo; double hi; int bdir; int bidx; int ut; int sp; };
struct OBk    { bool ok; int idx; int dir; double lo; double hi; bool mitigated; bool invalid; };
struct Elli
  {
   bool   has; bool valid; int m; string state;
   Swing  pts[7]; int npts; double L[6]; double retr;
   bool   r0; bool r1; bool r2; bool r3; string r2txt;
   double inval; double w4lo; double w4hi; bool hasW5; double w5a; double w5b; double vcap; string alt;
   bool   hasExt; double ext[3];
  };
struct Plan
  {
   string name; bool available; int ncond; bool cond[6]; string cname[6]; string ctext[6];
   double zlo; double zhi; double entry; double sl; double tp1; double tp2; double tp3; double rr;
   string slb; string tp1b; string tp2b; string tp3b; bool cancelled; int ntrig; string trig;
  };

class CTF
  {
public:
   ENUM_TIMEFRAMES   tf;
   string            name;
   MqlRates          r[];
   int               n;
   double            atr[];
   Swing             sw[];
   int               nsw;
   Swing             pend;
   bool              hasPend;
   int               trend;
   string            label;
   double            bosLevel;
   int               bosIdx;
   int               bosDir;
   double            chochLevel;
   bool              chochFired;
  };

//--- buffers -----------------------------------------------------------
double B0[], B1[], B2[], B3[], B4[], B5[], B6[], B7[], B8[], B9[], B10[], B11[], B12[], B13[];

//--- state ------------------------------------------------------------
CTF    TW1, TD1, TH4, TH1, TM15, TM5;
double g_pip, g_price, g_bid, g_ask, g_spread;
int    g_bias;
Elli   g_ew;
Level  g_lv[];  int g_nlv;
Zone   g_z[];   int g_nz;
int    g_res[]; int g_nres;
int    g_sup[]; int g_nsup;
SnDZ   g_snd[]; int g_nsnd;
TLine  g_tl[];  int g_ntl;  bool g_wedge;
Vote   g_v[];   int g_nv;
FVGz   g_fvg[]; int g_nfvg;
Liq    g_liq[]; int g_nliq;
OBk    g_ob;
bool   g_hasDR; double g_drHi, g_drLo;
double g_sellPts, g_buyPts, g_sellPct, g_buyPct;
Plan   g_pa, g_pb; int g_chosen;
double g_lots, g_lotsRaw, g_projEq, g_projMargin, g_projML, g_openRiskPct, g_soPrice;
bool   g_guardPass; string g_guardTxt; bool g_hasGuard;
bool   g_step[6]; string g_stepTxt[6];
string g_verdict; int g_state;
datetime g_lastM5 = 0;
bool   g_ready = false;
int    g_lastAlertState = -1;

//+------------------------------------------------------------------+
int OnInit()
  {
   SetIndexBuffer(0, B0, INDICATOR_DATA);   SetIndexBuffer(1, B1, INDICATOR_DATA);
   SetIndexBuffer(2, B2, INDICATOR_DATA);   SetIndexBuffer(3, B3, INDICATOR_DATA);
   SetIndexBuffer(4, B4, INDICATOR_DATA);   SetIndexBuffer(5, B5, INDICATOR_DATA);
   SetIndexBuffer(6, B6, INDICATOR_DATA);   SetIndexBuffer(7, B7, INDICATOR_DATA);
   SetIndexBuffer(8, B8, INDICATOR_DATA);   SetIndexBuffer(9, B9, INDICATOR_DATA);
   SetIndexBuffer(10, B10, INDICATOR_DATA); SetIndexBuffer(11, B11, INDICATOR_DATA);
   SetIndexBuffer(12, B12, INDICATOR_DATA); SetIndexBuffer(13, B13, INDICATOR_DATA);
   PlotIndexSetInteger(0, PLOT_ARROW, 234);
   PlotIndexSetInteger(1, PLOT_ARROW, 233);
   string labels[14] = {"SOP sell", "SOP buy", "Bias", "Seller%", "Buyer%", "State", "Entry lo", "Entry hi",
                        "SL", "TP1", "TP2", "TP3", "Lots", "Guard"};
   for(int i = 0; i < 14; i++)
     {
      if(i >= 2)
         PlotIndexSetInteger(i, PLOT_DRAW_TYPE, DRAW_NONE);
      PlotIndexSetString(i, PLOT_LABEL, labels[i]);
      PlotIndexSetDouble(i, PLOT_EMPTY_VALUE, EMPTY_VALUE);
     }
   IndicatorSetString(INDICATOR_SHORTNAME, "StructureWave_SMC");
   if(InpPipSize > 0)
      g_pip = InpPipSize;
   else
     {
      int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
      g_pip = (dg == 5 || dg == 3) ? _Point * 10 : _Point;
     }
   EventSetTimer(5);
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   ObjectsDeleteAll(0, PFX);
   Comment("");
  }

int OnCalculate(const int rates_total, const int prev_calculated, const datetime &time[],
                const double &open[], const double &high[], const double &low[], const double &close[],
                const long &tick_volume[], const long &volume[], const int &spread[])
  {
   SetSeries();
   if(prev_calculated == 0)
     {
      ArrayInitialize(B0, EMPTY_VALUE); ArrayInitialize(B1, EMPTY_VALUE); ArrayInitialize(B2, EMPTY_VALUE);
      ArrayInitialize(B3, EMPTY_VALUE); ArrayInitialize(B4, EMPTY_VALUE); ArrayInitialize(B5, EMPTY_VALUE);
      ArrayInitialize(B6, EMPTY_VALUE); ArrayInitialize(B7, EMPTY_VALUE); ArrayInitialize(B8, EMPTY_VALUE);
      ArrayInitialize(B9, EMPTY_VALUE); ArrayInitialize(B10, EMPTY_VALUE); ArrayInitialize(B11, EMPTY_VALUE);
      ArrayInitialize(B12, EMPTY_VALUE); ArrayInitialize(B13, EMPTY_VALUE);
     }
   else
      for(int i = 0; i < rates_total - prev_calculated && i < rates_total; i++)
        {
         B0[i] = EMPTY_VALUE; B1[i] = EMPTY_VALUE; B2[i] = EMPTY_VALUE; B3[i] = EMPTY_VALUE; B4[i] = EMPTY_VALUE;
         B5[i] = EMPTY_VALUE; B6[i] = EMPTY_VALUE; B7[i] = EMPTY_VALUE; B8[i] = EMPTY_VALUE; B9[i] = EMPTY_VALUE;
         B10[i] = EMPTY_VALUE; B11[i] = EMPTY_VALUE; B12[i] = EMPTY_VALUE; B13[i] = EMPTY_VALUE;
        }
   datetime m5 = iTime(_Symbol, PERIOD_M5, 0);
   if(!g_ready || m5 != g_lastM5)
      if(Recalc())
         g_lastM5 = m5;
   if(g_ready)
      WriteBuffers(high[rates_total - 1], low[rates_total - 1]);   // OnCalculate arrays are not series
   return(rates_total);
  }

void OnTimer()
  {
   datetime m5 = iTime(_Symbol, PERIOD_M5, 0);
   if(!g_ready || m5 != g_lastM5)
      if(Recalc())
        {
         g_lastM5 = m5;
         ChartRedraw();
        }
  }

void SetSeries()
  {
   ArraySetAsSeries(B0, true); ArraySetAsSeries(B1, true); ArraySetAsSeries(B2, true); ArraySetAsSeries(B3, true);
   ArraySetAsSeries(B4, true); ArraySetAsSeries(B5, true); ArraySetAsSeries(B6, true); ArraySetAsSeries(B7, true);
   ArraySetAsSeries(B8, true); ArraySetAsSeries(B9, true); ArraySetAsSeries(B10, true); ArraySetAsSeries(B11, true);
   ArraySetAsSeries(B12, true); ArraySetAsSeries(B13, true);
  }

double Ev(double x) { return x == 0 ? EMPTY_VALUE : x; }

void WriteBuffers(double hi0, double lo0)
  {
   if(ArraySize(B2) < 1)
      return;
   B2[0] = g_bias;
   B3[0] = g_sellPct;
   B4[0] = g_buyPct;
   B5[0] = g_state;
   Plan p;
   bool has = false;
   if(g_chosen == 1) { p = g_pa; has = true; }
   if(g_chosen == 2) { p = g_pb; has = true; }
   B6[0] = has ? p.zlo : EMPTY_VALUE;  B7[0] = has ? p.zhi : EMPTY_VALUE;
   B8[0] = has ? Ev(p.sl) : EMPTY_VALUE;  B9[0] = has ? Ev(p.tp1) : EMPTY_VALUE;
   B10[0] = has ? Ev(p.tp2) : EMPTY_VALUE; B11[0] = has ? Ev(p.tp3) : EMPTY_VALUE;
   B12[0] = g_lots;
   B13[0] = g_hasGuard ? (g_guardPass ? 1 : 0) : EMPTY_VALUE;
   B0[0] = (g_state == 2 && g_bias < 0) ? hi0 + 5 * g_pip : EMPTY_VALUE;
   B1[0] = (g_state == 2 && g_bias > 0) ? lo0 - 5 * g_pip : EMPTY_VALUE;
  }

//+------------------------------------------------------------------+
//| helpers                                                          |
//+------------------------------------------------------------------+
double Pips(double d) { return d / g_pip; }
bool   Beyond(double a, double b, int d) { return (a - b) * d > 0; }
string F5(double x) { return DoubleToString(x, 5); }
string F1(double x) { return DoubleToString(x, 1); }
string SideTxt(int s) { return s < 0 ? "seller" : (s > 0 ? "buyer" : "neutral"); }
int    Cmp(double sellers, double buyers) { return sellers > buyers ? -1 : (buyers > sellers ? 1 : 0); }
int    Sign(double x) { return x > 0 ? 1 : (x < 0 ? -1 : 0); }
int    BitCount(int m) { int c = 0; while(m != 0) { c += (m & 1); m >>= 1; } return c; }
string MethodName(int m)
  {
   switch(m)
     {
      case M_SND: return "SnD";
      case M_SBR: return "SBR";
      case M_TL: return "Trendline";
      case M_FIB: return "Fibonacci";
      case M_EW: return "Elliott";
     }
   return "Round";
  }

double AvgBody(CTF &t, int i, int period)
  {
   if(i < period) return -1;
   double s = 0;
   for(int k = i - period; k < i; k++) s += MathAbs(t.r[k].close - t.r[k].open);
   return s / period;
  }

double AvgVol(CTF &t, int i, int period)
  {
   if(i < period) return -1;
   double s = 0;
   for(int k = i - period; k < i; k++) s += (double)t.r[k].tick_volume;
   return s / period;
  }

//+------------------------------------------------------------------+
//| data + ATR + ZigZag + structure (Step 1A)                        |
//+------------------------------------------------------------------+
bool LoadTF(CTF &t, ENUM_TIMEFRAMES tf, string name, int count, int minBars)
  {
   t.tf = tf;
   t.name = name;
   ArraySetAsSeries(t.r, false);
   int got = CopyRates(_Symbol, tf, 1, count, t.r);   // start_pos 1: closed bars only
   if(got < minBars) { t.n = 0; return false; }
   t.n = got;
   ComputeATR(t);
   ZigZag(t);
   MarketStructure(t);
   return true;
  }

void ComputeATR(CTF &t)
  {
   ArrayResize(t.atr, t.n);
   double sum = 0;
   double tr[];
   ArrayResize(tr, t.n);
   for(int i = 0; i < t.n; i++)
     {
      double h = t.r[i].high, l = t.r[i].low;
      if(i == 0) tr[i] = h - l;
      else
        {
         double pc = t.r[i - 1].close;
         tr[i] = MathMax(h - l, MathMax(MathAbs(h - pc), MathAbs(l - pc)));
        }
      sum += tr[i];
      if(i >= InpATRPeriod) sum -= tr[i - InpATRPeriod];
      t.atr[i] = (i >= InpATRPeriod - 1) ? sum / InpATRPeriod : -1;
     }
  }

void AddSwing(CTF &t, int idx, double price, int kind, int conf)
  {
   ArrayResize(t.sw, t.nsw + 1);
   t.sw[t.nsw].idx = idx; t.sw[t.nsw].price = price; t.sw[t.nsw].kind = kind; t.sw[t.nsw].conf = conf;
   t.nsw++;
  }

int ArgMinLow(CTF &t, int a, int b)  { int k = a; for(int i = a; i <= b; i++) if(t.r[i].low < t.r[k].low) k = i; return k; }
int ArgMaxHigh(CTF &t, int a, int b) { int k = a; for(int i = a; i <= b; i++) if(t.r[i].high > t.r[k].high) k = i; return k; }

void ZigZag(CTF &t)
  {
   t.nsw = 0;
   ArrayResize(t.sw, 0);
   t.hasPend = false;
   int s = -1;
   for(int i = 0; i < t.n; i++) if(t.atr[i] > 0) { s = i; break; }
   if(s < 0) return;
   int dir = 0, hi = s, lo = s;
   for(int i = s; i < t.n; i++)
     {
      double a = t.atr[i] * InpSwingATR;
      double H = t.r[i].high, L = t.r[i].low;
      if(dir == 0)
        {
         if(H > t.r[hi].high) hi = i;
         if(L < t.r[lo].low) lo = i;
         if(hi < i && t.r[hi].high - L >= a)
           { AddSwing(t, hi, t.r[hi].high, 1, i); dir = -1; lo = ArgMinLow(t, hi + 1, i); }
         else if(lo < i && H - t.r[lo].low >= a)
           { AddSwing(t, lo, t.r[lo].low, -1, i); dir = 1; hi = ArgMaxHigh(t, lo + 1, i); }
        }
      else if(dir == 1)
        {
         if(H > t.r[hi].high) hi = i;
         else if(t.r[hi].high - L >= a)
           { AddSwing(t, hi, t.r[hi].high, 1, i); dir = -1; lo = ArgMinLow(t, hi + 1, i); }
        }
      else
        {
         if(L < t.r[lo].low) lo = i;
         else if(H - t.r[lo].low >= a)
           { AddSwing(t, lo, t.r[lo].low, -1, i); dir = 1; hi = ArgMaxHigh(t, lo + 1, i); }
        }
     }
   if(dir == 1)  { t.pend.idx = hi; t.pend.price = t.r[hi].high; t.pend.kind = 1;  t.pend.conf = -1; t.hasPend = true; }
   if(dir == -1) { t.pend.idx = lo; t.pend.price = t.r[lo].low;  t.pend.kind = -1; t.pend.conf = -1; t.hasPend = true; }
  }

// newest swing of `kind` closed beyond; returns false if none
bool LatestBreak(CTF &t, int kind, double &level, int &bidx)
  {
   for(int s = t.nsw - 1; s >= 0; s--)
     {
      if(t.sw[s].kind != kind) continue;
      for(int k = t.sw[s].idx + 1; k < t.n; k++)
        {
         if((kind == -1 && t.r[k].close < t.sw[s].price) || (kind == 1 && t.r[k].close > t.sw[s].price))
           { level = t.sw[s].price; bidx = k; return true; }
        }
     }
   return false;
  }

int LastSwingIdx(CTF &t, int kind, int skip)   // index into t.sw of the (skip+1)-th newest swing of kind
  {
   int c = 0;
   for(int s = t.nsw - 1; s >= 0; s--)
      if(t.sw[s].kind == kind) { if(c == skip) return s; c++; }
   return -1;
  }

void MarketStructure(CTF &t)
  {
   t.trend = 0; t.label = "range"; t.bosLevel = 0; t.bosIdx = -1; t.bosDir = 0; t.chochLevel = 0; t.chochFired = false;
   Swing hs[];
   Swing ls[];
   int nh = 0, nl = 0;
   for(int s = 0; s < t.nsw; s++)
     {
      if(t.sw[s].kind == 1) { ArrayResize(hs, nh + 1); hs[nh++] = t.sw[s]; }
      else                  { ArrayResize(ls, nl + 1); ls[nl++] = t.sw[s]; }
     }
   // a running leg that already CLOSED beyond the previous swing (BOS) made the newest LL / HH
   if(t.hasPend && t.pend.kind == -1 && nl > 0 && t.pend.price < ls[nl - 1].price && ClosedBeyond(t, ls[nl - 1], -1))
     { ArrayResize(ls, nl + 1); ls[nl++] = t.pend; }
   if(t.hasPend && t.pend.kind == 1 && nh > 0 && t.pend.price > hs[nh - 1].price && ClosedBeyond(t, hs[nh - 1], 1))
     { ArrayResize(hs, nh + 1); hs[nh++] = t.pend; }
   if(nh < 2 || nl < 2) { t.label = "not enough swings"; return; }
   double h1 = hs[nh - 2].price, h2 = hs[nh - 1].price, l1 = ls[nl - 2].price, l2 = ls[nl - 1].price;
   if(h2 < h1 && l2 < l1)
     {
      t.trend = -1; t.label = "bearish (LH+LL)"; t.chochLevel = h2;
      for(int k = hs[nh - 1].idx + 1; k < t.n; k++) if(t.r[k].close > h2) { t.chochFired = true; break; }
     }
   else if(h2 > h1 && l2 > l1)
     {
      t.trend = 1; t.label = "bullish (HH+HL)"; t.chochLevel = l2;
      for(int k = ls[nl - 1].idx + 1; k < t.n; k++) if(t.r[k].close < l2) { t.chochFired = true; break; }
     }
   else t.label = "range (mixed swings)";
   if(t.chochFired) { t.trend = 0; t.label = "CHoCH printed -> range"; }
   double lvD = 0, lvU = 0; int iD = -1, iU = -1;
   bool bD = LatestBreak(t, -1, lvD, iD), bU = LatestBreak(t, 1, lvU, iU);
   if(t.trend == -1 && bD) { t.bosLevel = lvD; t.bosIdx = iD; t.bosDir = -1; }
   else if(t.trend == 1 && bU) { t.bosLevel = lvU; t.bosIdx = iU; t.bosDir = 1; }
   else if(t.trend == 0)
     {
      if(bD && (!bU || iD > iU)) { t.bosLevel = lvD; t.bosIdx = iD; t.bosDir = -1; }
      else if(bU) { t.bosLevel = lvU; t.bosIdx = iU; t.bosDir = 1; }
     }
  }

bool ClosedBeyond(CTF &t, Swing &w, int dir)
  {
   for(int k = w.idx + 1; k < t.n; k++)
      if((dir == -1 && t.r[k].close < w.price) || (dir == 1 && t.r[k].close > w.price)) return true;
   return false;
  }

//+------------------------------------------------------------------+
//| Step 1B Elliott                                                  |
//+------------------------------------------------------------------+
void Elliott(CTF &t, int bias, Elli &e, bool withHigher)
  {
   ZeroMemory(e);
   e.state = "no count";
   if(bias == 0) { e.state = "no bias - Elliott not applied"; return; }
   Swing all[];
   int na = t.nsw + (t.hasPend ? 1 : 0);
   ArrayResize(all, na);
   for(int i = 0; i < t.nsw; i++) all[i] = t.sw[i];
   if(t.hasPend) all[na - 1] = t.pend;
   int startKind = (bias == -1) ? 1 : -1;
   int d = bias;
   int order[4] = {5, 6, 4, 7};
   for(int oi = 0; oi < 4; oi++)
     {
      int m = order[oi];
      int k = na - m;
      if(k < 0 || all[k].kind != startKind) continue;
      e.has = true; e.m = m; e.npts = m;
      double P[7];
      for(int j = 0; j < m; j++) { e.pts[j] = all[k + j]; P[j] = all[k + j].price; }
      for(int j = 0; j < m - 1; j++) e.L[j] = MathAbs(P[j + 1] - P[j]);
      e.r0 = (P[3] - P[1]) * d > 0;
      e.retr = e.L[0] > 0 ? e.L[1] / e.L[0] * 100.0 : 999;
      e.r1 = e.retr < 100;
      e.vcap = 0;
      if(m >= 7) { e.r2 = e.L[2] > MathMin(e.L[0], e.L[4]); e.r2txt = "i/iii/v known"; }
      else if(m == 6)
        {
         if(e.L[2] >= e.L[0]) { e.r2 = true; e.r2txt = "iii >= i"; }
         else { e.vcap = P[4] + d * e.L[2]; e.r2 = e.L[4] < e.L[2]; e.r2txt = "iii < i: v capped at " + F5(e.vcap); }
        }
      else { e.r2 = true; e.r2txt = (e.L[2] >= e.L[0]) ? "iii >= i" : "iii < i: conditional, v must be < iii"; }
      e.r3 = (m >= 5) ? ((P[4] - P[1]) * d > 0) : true;
      e.valid = e.r0 && e.r1 && e.r2 && e.r3;
      if(m == 4) e.state = "wave iii in progress";
      if(m == 5) e.state = "wave iv in progress";
      if(m == 6) e.state = "wave v in progress";
      if(m == 7) e.state = "5 waves complete - corrective";
      e.inval = (m <= 6) ? P[1] : P[5];
      double a = P[3] + 0.236 * (P[2] - P[3]), b = P[3] + 0.5 * (P[2] - P[3]);
      e.w4lo = MathMin(a, b); e.w4hi = MathMax(a, b);
      if(m >= 5) { e.hasW5 = true; e.w5a = P[4] + d * e.L[0]; e.w5b = P[4] + d * 0.618 * MathAbs(P[3] - P[0]); }
      if(e.retr >= 61.8) e.alt = "sharp ii (" + DoubleToString(e.retr, 0) + "%) -> sideways iv";
      else if(e.retr <= 38.2) e.alt = "shallow ii (" + DoubleToString(e.retr, 0) + "%) -> sharp iv";
      else e.alt = "ii " + DoubleToString(e.retr, 0) + "%";
      if(!e.valid) e.state += " - INVALID";
      break;
     }
   if(withHigher)
     {
      Elli h;
      Elliott(TD1, bias, h, false);
      if(h.valid && h.npts >= 3)
        {
         double w1 = MathAbs(h.pts[1].price - h.pts[0].price);
         double rr[3] = {1.618, 2.0, 2.618};
         e.hasExt = true;
         for(int i = 0; i < 3; i++) e.ext[i] = h.pts[2].price + d * rr[i] * w1;
        }
     }
  }

//+------------------------------------------------------------------+
//| Step 2 levels                                                    |
//+------------------------------------------------------------------+
void AddLevel(int method, double lo, double hi, string label)
  {
   ArrayResize(g_lv, g_nlv + 1);
   g_lv[g_nlv].method = method; g_lv[g_nlv].lo = MathMin(lo, hi); g_lv[g_nlv].hi = MathMax(lo, hi); g_lv[g_nlv].label = label;
   g_nlv++;
  }

bool IsBase(CTF &t, int i)
  {
   double rng = t.r[i].high - t.r[i].low;
   return rng > 0 && MathAbs(t.r[i].close - t.r[i].open) <= InpBaseBodyRatio * rng;
  }

void FindSnD(CTF &t, int lookback)
  {
   int n = t.n;
   int i = MathMax(1, n - lookback);
   while(i < n - 1)
     {
      if(!IsBase(t, i) || t.atr[i] <= 0) { i++; continue; }
      int j = i;
      while(j + 1 < n && IsBase(t, j + 1) && (j + 1 - i + 1) <= InpBaseMax) j++;
      if(j + 1 >= n) break;
      int e = MathMin(n - 1, j + InpImpulseBars);
      double bhi = -DBL_MAX, blo = DBL_MAX;
      for(int k = i; k <= j; k++) { bhi = MathMax(bhi, t.r[k].high); blo = MathMin(blo, t.r[k].low); }
      double minL = DBL_MAX, maxH = -DBL_MAX;
      for(int k = j + 1; k <= e; k++) { minL = MathMin(minL, t.r[k].low); maxH = MathMax(maxH, t.r[k].high); }
      double a = t.atr[j], drop = blo - minL, rally = maxH - bhi;
      int kind = 0;
      if(drop >= InpImpulseATR * a && drop >= rally) kind = -1;
      else if(rally >= InpImpulseATR * a) kind = 1;
      if(kind == 0) { i++; continue; }
      SnDZ z;
      z.kind = kind; z.tf = t.name; z.start = i; z.end = j;
      string legIn = (t.r[i - 1].close > t.r[i - 1].open) ? "R" : "D";
      z.pattern = legIn + "B" + (kind == -1 ? "D" : "R");
      if(kind == -1)
        { z.prox = DBL_MAX; for(int k = i; k <= j; k++) z.prox = MathMin(z.prox, MathMin(t.r[k].open, t.r[k].close)); z.dist = bhi; }
      else
        { z.prox = -DBL_MAX; for(int k = i; k <= j; k++) z.prox = MathMax(z.prox, MathMax(t.r[k].open, t.r[k].close)); z.dist = blo; }
      z.status = 0; z.touches = 0;     // 0 fresh, 1 tested, 2 broken
      bool inside = true;
      for(int k = e + 1; k < n; k++)
        {
         if((kind == -1 && t.r[k].close > z.dist) || (kind == 1 && t.r[k].close < z.dist)) { z.status = 2; break; }
         bool nowIn = (kind == -1) ? (t.r[k].high >= z.prox) : (t.r[k].low <= z.prox);
         if(nowIn && !inside) z.touches++;
         inside = nowIn;
        }
      if(z.status != 2 && z.touches > 0) z.status = 1;
      ArrayResize(g_snd, g_nsnd + 1);
      g_snd[g_nsnd] = z;
      g_nsnd++;
      i = j + 1;
     }
  }

void SBRLevels(CTF &t, int lookback)
  {
   for(int s = 0; s < t.nsw; s++)
     {
      Swing w = t.sw[s];
      if(w.idx < t.n - lookback) continue;
      int brk = -1;
      for(int k = w.idx + 1; k < t.n; k++)
         if((w.kind == -1 && t.r[k].close < w.price) || (w.kind == 1 && t.r[k].close > w.price)) { brk = k; break; }
      if(brk < 0) continue;
      bool reclaimed = false;
      for(int k = brk + 1; k < t.n; k++)
         if((w.kind == -1 && t.r[k].close > w.price) || (w.kind == 1 && t.r[k].close < w.price)) { reclaimed = true; break; }
      if(reclaimed) continue;
      if(w.kind == -1)
         AddLevel(M_SBR, w.price, MathMin(t.r[w.idx].open, t.r[w.idx].close), t.name + " SBR old low " + F5(w.price));
      else
         AddLevel(M_SBR, MathMax(t.r[w.idx].open, t.r[w.idx].close), w.price, t.name + " RBS old high " + F5(w.price));
     }
  }

double TLAt(TLine &l, double idx) { return l.p2 + l.slope * (idx - l.i2); }

int Trendlines(CTF &t, TLine &arr[], bool &wedge)
  {
   ArrayResize(arr, 0);
   int no = 0;
   wedge = false;
   for(int pass = 0; pass < 2; pass++)
     {
      int k = (pass == 0) ? 1 : -1;
      int s2 = LastSwingIdx(t, k, 0), s1 = LastSwingIdx(t, k, 1);
      if(s1 < 0) continue;
      TLine l;
      l.kind = k; l.i1 = t.sw[s1].idx; l.p1 = t.sw[s1].price; l.i2 = t.sw[s2].idx; l.p2 = t.sw[s2].price;
      l.slope = (l.p2 - l.p1) / (l.i2 - l.i1);
      l.now = l.p2 + l.slope * (t.n - l.i2);
      l.touches = 2;
      for(int s = 0; s < t.nsw; s++)
        {
         if(s == s1 || s == s2 || t.sw[s].kind != k) continue;
         if(MathAbs(t.sw[s].price - TLAt(l, t.sw[s].idx)) <= InpTLTouchATR * t.atr[t.sw[s].idx]) l.touches++;
        }
      if(t.hasPend && t.pend.kind == k && MathAbs(t.pend.price - TLAt(l, t.pend.idx)) <= InpTLTouchATR * t.atr[t.pend.idx])
         l.touches++;
      l.strong = l.touches >= 3;
      l.broken = false;
      for(int i = l.i2 + 1; i < t.n; i++)
        {
         double v = TLAt(l, i);
         if((k == 1 && t.r[i].close > v) || (k == -1 && t.r[i].close < v)) { l.broken = true; break; }
        }
      ArrayResize(arr, no + 1);
      arr[no] = l;
      no++;
     }
   if(no == 2)
      wedge = (arr[0].slope - arr[1].slope) < 0 && arr[0].now > arr[1].now;
   return no;
  }

void FibLevels(CTF &t, int bias)
  {
   if(t.nsw < 2) return;
   Swing a = t.sw[t.nsw - 2], b = t.sw[t.nsw - 1];
   double rr[5] = {0.236, 0.382, 0.5, 0.618, 0.786};
   for(int i = 0; i < 5; i++)
     {
      double p = b.price + rr[i] * (a.price - b.price);
      AddLevel(M_FIB, p, p, t.name + " " + DoubleToString(rr[i] * 100, 1) + "% retr");
     }
   int want = -bias;
   for(int s = t.nsw - 2; s >= 0; s--)
     {
      Swing A = t.sw[s], B = t.sw[s + 1];
      int legDir = (B.price > A.price) ? 1 : -1;
      if(bias == 0 || legDir == want)
        {
         double ex[2] = {1.272, 1.618};
         for(int i = 0; i < 2; i++)
           {
            double p = B.price - ex[i] * (B.price - A.price);
            AddLevel(M_FIB, p, p, t.name + " " + DoubleToString(ex[i], 3) + " ext");
           }
         break;
        }
     }
  }

void SortLevels()
  {
   for(int i = 1; i < g_nlv; i++)
     {
      Level key = g_lv[i];
      int j = i - 1;
      while(j >= 0 && g_lv[j].lo > key.lo) { g_lv[j + 1] = g_lv[j]; j--; }
      g_lv[j + 1] = key;
     }
  }

void ClusterLevels()
  {
   SortLevels();
   double tol = InpClusterPips * g_pip, cap = InpMaxZonePips * g_pip;
   g_nz = 0;
   ArrayResize(g_z, 0);
   for(int i = 0; i < g_nlv; i++)
     {
      if(g_nz > 0 && g_lv[i].lo - g_z[g_nz - 1].hi <= tol)
        {
         double nhi = MathMax(g_z[g_nz - 1].hi, g_lv[i].hi);
         if(nhi - g_z[g_nz - 1].lo <= MathMax(cap, MathMax(g_lv[i].hi - g_lv[i].lo, g_z[g_nz - 1].hi - g_z[g_nz - 1].lo)))
           {
            g_z[g_nz - 1].hi = nhi;
            g_z[g_nz - 1].mask |= (1 << g_lv[i].method);
            g_z[g_nz - 1].nitems++;
            g_z[g_nz - 1].items += "; " + g_lv[i].label;
            continue;
           }
        }
      ArrayResize(g_z, g_nz + 1);
      g_z[g_nz].lo = g_lv[i].lo; g_z[g_nz].hi = g_lv[i].hi; g_z[g_nz].mask = (1 << g_lv[i].method);
      g_z[g_nz].nitems = 1; g_z[g_nz].items = g_lv[i].label; g_z[g_nz].name = "";
      g_nz++;
     }
   // name R1.. ascending above price, S1.. descending below
   g_nres = 0; g_nsup = 0;
   ArrayResize(g_res, g_nz); ArrayResize(g_sup, g_nz);
   for(int i = 0; i < g_nz; i++)
     {
      double mid = (g_z[i].lo + g_z[i].hi) / 2;
      if(mid > g_price) g_res[g_nres++] = i; else g_sup[g_nsup++] = i;
     }
   for(int a = 1; a < g_nres; a++)
     { int key = g_res[a]; int b = a - 1; while(b >= 0 && g_z[g_res[b]].lo > g_z[key].lo) { g_res[b + 1] = g_res[b]; b--; } g_res[b + 1] = key; }
   for(int a = 1; a < g_nsup; a++)
     { int key = g_sup[a]; int b = a - 1; while(b >= 0 && g_z[g_sup[b]].hi < g_z[key].hi) { g_sup[b + 1] = g_sup[b]; b--; } g_sup[b + 1] = key; }
   for(int i = 0; i < g_nres; i++) g_z[g_res[i]].name = "R" + IntegerToString(i + 1);
   for(int i = 0; i < g_nsup; i++) g_z[g_sup[i]].name = "S" + IntegerToString(i + 1);
  }

int Score(int zi) { return BitCount(g_z[zi].mask); }

string Methods(int zi)
  {
   string s = "";
   for(int m = 0; m < 6; m++)
      if((g_z[zi].mask & (1 << m)) != 0) s += (s == "" ? "" : ",") + MethodName(m);
   return s;
  }

void BuildLevels()
  {
   g_nlv = 0; ArrayResize(g_lv, 0);
   g_nsnd = 0; ArrayResize(g_snd, 0);
   FindSnD(TH4, 300);
   FindSnD(TD1, 150);
   double cap = InpMaxZonePips * g_pip;
   for(int i = 0; i < g_nsnd; i++)
     {
      if(g_snd[i].status == 2) continue;
      string tag = g_snd[i].tf + (g_snd[i].kind == -1 ? " supply " : " demand ") + g_snd[i].pattern;
      if(MathAbs(g_snd[i].prox - g_snd[i].dist) <= cap) AddLevel(M_SND, g_snd[i].prox, g_snd[i].dist, tag);
      else { AddLevel(M_SND, g_snd[i].prox, g_snd[i].prox, tag + " proximal"); AddLevel(M_SND, g_snd[i].dist, g_snd[i].dist, tag + " distal"); }
     }
   SBRLevels(TH4, 300);
   SBRLevels(TD1, 150);
   g_ntl = Trendlines(TH4, g_tl, g_wedge);
   for(int i = 0; i < g_ntl; i++)
      if(!g_tl[i].broken)
         AddLevel(M_TL, g_tl[i].now, g_tl[i].now, "H4 " + (g_tl[i].kind == 1 ? "resistance" : "support") + " TL" + (g_tl[i].strong ? " (strong)" : ""));
   FibLevels(TH4, g_bias);
   FibLevels(TD1, g_bias);
   if(g_ew.valid)
     {
      AddLevel(M_EW, g_ew.inval, g_ew.inval, "EW invalidation");
      AddLevel(M_EW, g_ew.w4lo, g_ew.w4hi, "EW wave-iv zone");
      if(g_ew.hasW5) { AddLevel(M_EW, g_ew.w5a, g_ew.w5a, "EW v = i"); AddLevel(M_EW, g_ew.w5b, g_ew.w5b, "EW v = 0.618 x (0-iii)"); }
      if(g_ew.hasExt) for(int i = 0; i < 3; i++) AddLevel(M_EW, g_ew.ext[i], g_ew.ext[i], "EW higher-degree ext");
     }
   double step = InpRoundStepPips * g_pip, span = InpRoundSpanPips * g_pip;
   int k0 = (int)MathFloor((g_price - span) / step), k1 = (int)MathCeil((g_price + span) / step);
   for(int k = k0; k <= k1; k++) AddLevel(M_ROUND, k * step, k * step, "round " + DoubleToString(k * step, 4));
   // keep levels within the span
   int w = 0;
   for(int i = 0; i < g_nlv; i++)
      if(MathAbs(g_lv[i].lo - g_price) <= span || MathAbs(g_lv[i].hi - g_price) <= span) g_lv[w++] = g_lv[i];
   g_nlv = w;
   ArrayResize(g_lv, g_nlv);
   ClusterLevels();
  }

//+------------------------------------------------------------------+
//| Step 3 momentum                                                  |
//+------------------------------------------------------------------+
void AddVote(string factor, string tf, int w, int side, string detail)
  {
   ArrayResize(g_v, g_nv + 1);
   g_v[g_nv].factor = factor; g_v[g_nv].tf = tf; g_v[g_nv].w = w; g_v[g_nv].side = side; g_v[g_nv].detail = detail;
   g_nv++;
  }

void FindFVG(CTF &t, int lookback)
  {
   for(int i = MathMax(2, t.n - lookback); i < t.n; i++)
     {
      FVGz g;
      g.tf = t.name; g.idx = i; g.filled = false;
      if(t.r[i - 2].low > t.r[i].high)
        {
         g.dir = -1; g.lo = t.r[i].high; g.hi = t.r[i - 2].low;
         for(int k = i + 1; k < t.n; k++) if(t.r[k].high >= g.hi) { g.filled = true; break; }
        }
      else if(t.r[i - 2].high < t.r[i].low)
        {
         g.dir = 1; g.lo = t.r[i - 2].high; g.hi = t.r[i].low;
         for(int k = i + 1; k < t.n; k++) if(t.r[k].low <= g.lo) { g.filled = true; break; }
        }
      else continue;
      ArrayResize(g_fvg, g_nfvg + 1);
      g_fvg[g_nfvg++] = g;
     }
  }

void FindLiquidity(CTF &t)
  {
   double tol = InpLiqPips * g_pip;
   for(int pass = 0; pass < 2; pass++)
     {
      int k = (pass == 0) ? 1 : -1;
      int ids[]; int np = 0;
      ArrayResize(ids, t.nsw);
      for(int s = 0; s < t.nsw; s++) if(t.sw[s].kind == k) ids[np++] = s;
      for(int a = 0; a < np; a++)
         for(int b = a + 1; b < MathMin(a + 4, np); b++)
           {
            Swing A = t.sw[ids[a]], B = t.sw[ids[b]];
            if(MathAbs(A.price - B.price) > tol) continue;
            double lvl = (k == 1) ? MathMax(A.price, B.price) : MathMin(A.price, B.price);
            bool dup = false;
            for(int q = 0; q < g_nliq; q++) if(g_liq[q].kind == k && MathAbs(g_liq[q].price - lvl) < 1e-9) dup = true;
            if(dup) continue;
            bool swept = false;
            for(int i = B.idx + 1; i < t.n; i++)
               if((k == 1 && t.r[i].high > lvl) || (k == -1 && t.r[i].low < lvl)) { swept = true; break; }
            ArrayResize(g_liq, g_nliq + 1);
            g_liq[g_nliq].kind = k; g_liq[g_nliq].tf = t.name; g_liq[g_nliq].price = lvl; g_liq[g_nliq].idx = B.idx; g_liq[g_nliq].swept = swept;
            g_nliq++;
           }
     }
  }

void FindOB(CTF &t)
  {
   g_ob.ok = false;
   if(t.bosIdx < 0 || t.bosDir == 0) return;
   int d = t.bosDir, j = t.bosIdx;
   while(j > 0 && Sign(t.r[j].close - t.r[j].open) == d) j--;
   if(Sign(t.r[j].close - t.r[j].open) != -d) return;
   g_ob.ok = true; g_ob.idx = j; g_ob.dir = d; g_ob.lo = t.r[j].low; g_ob.hi = t.r[j].high;
   g_ob.mitigated = false; g_ob.invalid = false;
   for(int k = t.bosIdx + 1; k < t.n; k++)
     {
      if(d == -1) { if(t.r[k].high >= g_ob.lo) g_ob.mitigated = true; if(t.r[k].close > g_ob.hi) g_ob.invalid = true; }
      else        { if(t.r[k].low <= g_ob.hi) g_ob.mitigated = true; if(t.r[k].close < g_ob.lo) g_ob.invalid = true; }
     }
  }

void Sideways(CTF &t, int minBars, BoxR &bx)
  {
   ZeroMemory(bx);
   bx.ok = false;
   int n = t.n, i = MathMax(0, n - 120);
   while(i < n)
     {
      if(t.atr[i] <= 0) { i++; continue; }
      double lo = t.r[i].low, hi = t.r[i].high;
      int j = i;
      while(j + 1 < n && MathMax(hi, t.r[j + 1].high) - MathMin(lo, t.r[j + 1].low) <= InpRangeATR * t.atr[j + 1])
        { j++; lo = MathMin(lo, t.r[j].low); hi = MathMax(hi, t.r[j].high); }
      if(j - i + 1 >= minBars) { bx.ok = true; bx.start = i; bx.end = j; bx.lo = lo; bx.hi = hi; i = j + 1; }
      else i++;
     }
   if(!bx.ok) return;
   bx.bdir = 0; bx.bidx = -1; bx.ut = -1; bx.sp = -1;
   for(int k = bx.end + 1; k < n; k++)
     {
      double a = t.atr[k];
      if(t.r[k].close > bx.hi + InpBreakoutATR * a) { bx.bdir = 1; bx.bidx = k; break; }
      if(t.r[k].close < bx.lo - InpBreakoutATR * a) { bx.bdir = -1; bx.bidx = k; break; }
      if(t.r[k].high > bx.hi && t.r[k].close <= bx.hi) bx.ut = k;
      if(t.r[k].low < bx.lo && t.r[k].close >= bx.lo) bx.sp = k;
     }
  }

int KindAt(CTF &t, int idx)
  {
   if(t.hasPend && t.pend.idx == idx) return t.pend.kind;
   for(int s = 0; s < t.nsw; s++) if(t.sw[s].idx == idx) return t.sw[s].kind;
   return 0;
  }

int Wyckoff(CTF &t, int bars, BoxR &bx, string &txt)
  {
   int sum = 0;
   txt = "";
   int n = t.n, lo_i = MathMax(2, n - bars);
   for(int k = lo_i; k < n; k++)
     {
      double av = AvgVol(t, k, 20);
      if(av <= 0 || t.atr[k] <= 0) continue;
      if((double)t.r[k].tick_volume >= 2.0 * av && (t.r[k].high - t.r[k].low) >= 1.5 * t.atr[k])
        {
         int kind = KindAt(t, k - 1);
         if(kind == 0) kind = KindAt(t, k);
         if(kind == 0 && k + 1 < n) kind = KindAt(t, k + 1);
         if(kind == 1) { sum -= 1; txt += "buying climax; "; }
         if(kind == -1) { sum += 1; txt += "selling climax; "; }
        }
     }
   // exhaustion at swing / pending extremes
   for(int s = 0; s <= t.nsw; s++)
     {
      Swing w;
      if(s < t.nsw) w = t.sw[s];
      else { if(!t.hasPend) break; w = t.pend; }
      int e = w.idx;
      if(e < lo_i || e < 2) continue;
      bool falling = t.r[e - 2].tick_volume > t.r[e - 1].tick_volume && t.r[e - 1].tick_volume > t.r[e].tick_volume;
      if(w.kind == -1 && falling && t.r[e - 1].low < t.r[e - 2].low && t.r[e].low < t.r[e - 1].low) { sum += 1; txt += "no supply; "; }
      if(w.kind == 1 && falling && t.r[e - 1].high > t.r[e - 2].high && t.r[e].high > t.r[e - 1].high) { sum -= 1; txt += "no demand; "; }
     }
   // absorption inside key zones
   for(int k = lo_i; k < n; k++)
     {
      double av = AvgVol(t, k, 20), ab = AvgBody(t, k, 20);
      if(av <= 0 || ab <= 0) continue;
      if((double)t.r[k].tick_volume >= 1.5 * av && MathAbs(t.r[k].close - t.r[k].open) <= 0.5 * ab)
        {
         bool done = false;
         for(int q = 0; q < g_nres && !done; q++)
           {
            int zi = g_res[q];
            if(Score(zi) < InpKeyScore) continue;
            if(t.r[k].high >= g_z[zi].lo && t.r[k].low <= g_z[zi].hi) { sum -= 1; txt += "absorption " + g_z[zi].name + "; "; done = true; }
           }
         for(int q = 0; q < g_nsup && !done; q++)
           {
            int zi = g_sup[q];
            if(Score(zi) < InpKeyScore) continue;
            if(t.r[k].high >= g_z[zi].lo && t.r[k].low <= g_z[zi].hi) { sum += 1; txt += "absorption " + g_z[zi].name + "; "; done = true; }
           }
        }
     }
   if(bx.ok && bx.ut >= 0 && bx.bdir != 1) { sum -= 1; txt += "upthrust; "; }
   if(bx.ok && bx.sp >= 0 && bx.bdir != -1) { sum += 1; txt += "spring; "; }
   if(txt == "") txt = "no event";
   return Sign(sum);
  }

void Momentum()
  {
   g_nv = 0; ArrayResize(g_v, 0);
   g_nfvg = 0; ArrayResize(g_fvg, 0);
   g_nliq = 0; ArrayResize(g_liq, 0);
   FindFVG(TH4, 150); FindFVG(TH1, 150);
   FindLiquidity(TH4); FindLiquidity(TH1);
   FindOB(TH4);
   int ih = LastSwingIdx(TH4, 1, 0), il = LastSwingIdx(TH4, -1, 0);
   g_hasDR = (ih >= 0 && il >= 0);
   if(g_hasDR)
     {
      g_drHi = TH4.sw[ih].price; g_drLo = TH4.sw[il].price;
      // the leg in progress may already have run beyond one end of the range
      if(TH4.hasPend && TH4.pend.kind == -1 && TH4.pend.price < g_drLo) g_drLo = TH4.pend.price;
      if(TH4.hasPend && TH4.pend.kind == 1 && TH4.pend.price > g_drHi) g_drHi = TH4.pend.price;
     }
   for(int pass = 0; pass < 2; pass++)
     {
      bool h4 = (pass == 0);
      int w = h4 ? 2 : 1, nb = h4 ? InpMomBarsH4 : InpMomBarsH1, rmin = h4 ? 8 : 10;
      string tf = h4 ? "H4" : "H1";
      // structure
      if(h4) AddVote("structure", tf, w, TH4.trend, TH4.label); else AddVote("structure", tf, w, TH1.trend, TH1.label);
      // big candles
      double sp = 0, bp = 0; int cs = 0, cb = 0, traps = 0;
      int n = h4 ? TH4.n : TH1.n;
      for(int i = MathMax(0, n - nb); i < n; i++)
        {
         double o = h4 ? TH4.r[i].open : TH1.r[i].open, c = h4 ? TH4.r[i].close : TH1.r[i].close;
         double ab = h4 ? AvgBody(TH4, i, 20) : AvgBody(TH1, i, 20);
         double body = MathAbs(c - o);
         if(ab <= 0 || body < InpBigBody * ab) continue;
         if(c < o)
           {
            sp += Pips(body); cs++;
            if(g_bias == 1) { double mx = -DBL_MAX; for(int k = i + 1; k < n; k++) mx = MathMax(mx, h4 ? TH4.r[k].high : TH1.r[k].high); if(mx > o) traps++; }
           }
         else
           {
            bp += Pips(body); cb++;
            if(g_bias == -1) { double mn = DBL_MAX; for(int k = i + 1; k < n; k++) mn = MathMin(mn, h4 ? TH4.r[k].low : TH1.r[k].low); if(mn < o) traps++; }
           }
        }
      AddVote("big candles", tf, w, Cmp(sp, bp), "sellers " + DoubleToString(sp, 0) + "p (" + IntegerToString(cs) + ") vs buyers " + DoubleToString(bp, 0) + "p (" + IntegerToString(cb) + ")");
      if(traps > 0) AddVote("trap", tf, w, g_bias, IntegerToString(traps) + " counter-trend big candle(s) retraced");
      // leg speed
      int side = 0; string lstxt = "n/a";
      if(h4) side = LegSpeedVote(TH4, lstxt); else side = LegSpeedVote(TH1, lstxt);
      AddVote("leg speed", tf, w, side, lstxt);
      // ranges
      BoxR bx;
      if(h4) Sideways(TH4, rmin, bx); else Sideways(TH1, rmin, bx);
      AddVote("range breakout", tf, w, bx.ok ? bx.bdir : 0,
              bx.ok ? ("box " + F5(bx.lo) + "-" + F5(bx.hi) + (bx.bdir == -1 ? " broke down" : (bx.bdir == 1 ? " broke up" : " no breakout"))) : "no range");
      // Wyckoff
      string wt = "";
      int ws = h4 ? Wyckoff(TH4, nb, bx, wt) : Wyckoff(TH1, nb, bx, wt);
      AddVote("Wyckoff", tf, w, ws, wt);
      // FVG displacement
      int fb = 0, fu = 0;
      for(int q = 0; q < g_nfvg; q++)
         if(g_fvg[q].tf == tf && g_fvg[q].idx >= n - nb) { if(g_fvg[q].dir == -1) fb++; else fu++; }
      AddVote("FVG displacement", tf, w, Cmp(fb, fu), IntegerToString(fb) + " bear vs " + IntegerToString(fu) + " bull FVGs");
     }
   if(g_ob.ok)
      AddVote("order block", "H4", 2, g_ob.invalid ? 0 : g_ob.dir, (g_ob.dir == -1 ? "bearish OB " : "bullish OB ") + F5(g_ob.lo) + "-" + F5(g_ob.hi));
   if(g_hasDR)
     {
      double pos = (g_price - g_drLo) / (g_drHi - g_drLo) * 100;
      AddVote("premium/discount", "H4", 2, pos > 50 ? -1 : (pos < 50 ? 1 : 0), "price at " + DoubleToString(pos, 0) + "% of range");
     }
   g_sellPts = 0; g_buyPts = 0;
   for(int i = 0; i < g_nv; i++) { if(g_v[i].side == -1) g_sellPts += g_v[i].w; if(g_v[i].side == 1) g_buyPts += g_v[i].w; }
   double tot = g_sellPts + g_buyPts;
   g_sellPct = tot > 0 ? g_sellPts / tot * 100 : 50;
   g_buyPct = tot > 0 ? 100 - g_sellPct : 50;
  }

int LegSpeedVote(CTF &t, string &txt)
  {
   if(t.nsw < 2) { txt = "not enough swings"; return 0; }
   Swing a = t.sw[t.nsw - 2], b = t.sw[t.nsw - 1];
   double ip = Pips(MathAbs(b.price - a.price));
   int ib = MathMax(b.idx - a.idx, 1);
   int idir = (b.price > a.price) ? 1 : -1;
   double ep; int ei;
   if(t.hasPend) { ep = t.pend.price; ei = t.pend.idx; } else { ep = t.r[t.n - 1].close; ei = t.n - 1; }
   double cp = Pips(MathAbs(ep - b.price));
   int cb = MathMax(ei - b.idx, 1);
   int cdir = (ep > b.price) ? 1 : -1;
   double is = ip / ib, cs = cp / cb;
   txt = "last " + DoubleToString(is, 1) + " vs current " + DoubleToString(cs, 1) + " p/bar, retrace " + DoubleToString(ip > 0 ? cp / ip * 100 : 0, 0) + "%";
   return (is >= cs) ? idir : cdir;
  }

//+------------------------------------------------------------------+
//| Step 4 entry                                                     |
//+------------------------------------------------------------------+
void PlanReset(Plan &p, string name)
  {
   p.name = name; p.available = false; p.ncond = 0; p.zlo = 0; p.zhi = 0; p.entry = 0; p.sl = 0;
   p.tp1 = 0; p.tp2 = 0; p.tp3 = 0; p.rr = 0; p.slb = ""; p.tp1b = ""; p.tp2b = ""; p.tp3b = "";
   p.cancelled = false; p.ntrig = 0; p.trig = "";
  }

void AddCond(Plan &p, string nm, bool ok, string txt)
  {
   if(p.ncond >= 6) return;
   p.cname[p.ncond] = nm; p.cond[p.ncond] = ok; p.ctext[p.ncond] = txt; p.ncond++;
  }

bool Armed(Plan &p)
  {
   if(!p.available) return false;
   for(int i = 0; i < p.ncond; i++) if(!p.cond[i]) return false;
   return true;
  }

bool SweptLiquidity(int d, double &lvl, string &txt)
  {
   int n = TH1.n, k = (d == -1) ? 1 : -1;
   double cand[]; string ctx[]; int nc = 0;
   for(int q = 0; q < g_nliq; q++)
      if(g_liq[q].kind == k)
        { ArrayResize(cand, nc + 1); ArrayResize(ctx, nc + 1); cand[nc] = g_liq[q].price; ctx[nc] = g_liq[q].tf + (k == 1 ? " equal highs " : " equal lows ") + F5(g_liq[q].price); nc++; }
   int pi = LastSwingIdx(TH1, k, 0);
   if(pi >= 0)
     { ArrayResize(cand, nc + 1); ArrayResize(ctx, nc + 1); cand[nc] = TH1.sw[pi].price; ctx[nc] = (k == 1 ? "prior H1 high " : "prior H1 low ") + F5(TH1.sw[pi].price); nc++; }
   double mx = -DBL_MAX, mn = DBL_MAX;
   for(int i = MathMax(0, n - InpSweepBarsH1); i < n; i++) { mx = MathMax(mx, TH1.r[i].high); mn = MathMin(mn, TH1.r[i].low); }
   double lc = TH1.r[n - 1].close;
   for(int c = 0; c < nc; c++)
     {
      if(d == -1 && mx > cand[c] && lc < cand[c]) { lvl = cand[c]; txt = ctx[c] + " swept"; return true; }
      if(d == 1 && mn < cand[c] && lc > cand[c]) { lvl = cand[c]; txt = ctx[c] + " swept"; return true; }
     }
   lvl = 0;
   txt = "no " + (d == -1 ? "buy" : "sell") + "-side liquidity swept in last " + IntegerToString(InpSweepBarsH1) + " H1 bars";
   return false;
  }

int Triggers(CTF &t, int d, double swept, string &acc)
  {
   int cnt = 0;
   int n = t.n;
   for(int k = MathMax(1, n - InpTriggerBars); k < n; k++)
     {
      double o = t.r[k].open, c = t.r[k].close, po = t.r[k - 1].open, pc = t.r[k - 1].close;
      string tm = TimeToString(t.r[k].time, TIME_MINUTES);
      if(d == -1)
        {
         if(c < o && pc > po && o >= pc && c <= po) { acc += t.name + " " + tm + " bearish engulfing; "; cnt++; }
         if(swept > 0 && t.r[k].high > swept && c < swept) { acc += t.name + " " + tm + " upthrust; "; cnt++; }
         int i2 = -1, i1 = -1;
         for(int s = t.nsw - 1; s >= 0; s--) if(t.sw[s].kind == -1 && t.sw[s].idx < k) { if(i2 < 0) i2 = s; else { i1 = s; break; } }
         if(i1 >= 0 && t.sw[i2].price > t.sw[i1].price && c < t.sw[i2].price && t.sw[i2].price <= pc) { acc += t.name + " " + tm + " CHoCH; "; cnt++; }
        }
      else
        {
         if(c > o && pc < po && o <= pc && c >= po) { acc += t.name + " " + tm + " bullish engulfing; "; cnt++; }
         if(swept > 0 && t.r[k].low < swept && c > swept) { acc += t.name + " " + tm + " spring; "; cnt++; }
         int i2 = -1, i1 = -1;
         for(int s = t.nsw - 1; s >= 0; s--) if(t.sw[s].kind == 1 && t.sw[s].idx < k) { if(i2 < 0) i2 = s; else { i1 = s; break; } }
         if(i1 >= 0 && t.sw[i2].price < t.sw[i1].price && c > t.sw[i2].price && t.sw[i2].price >= pc) { acc += t.name + " " + tm + " CHoCH; "; cnt++; }
        }
     }
   return cnt;
  }

double SLBuffer() { return MathMax(InpSLBufferPips * g_pip, InpSLBufferATR * TH4.atr[TH4.n - 1]) + g_spread * g_pip; }

void Targets(Plan &p, int d)
  {
   double e = p.entry, nearEdge = (d == -1) ? p.zlo : p.zhi;
   // TP1: nearest opposing zone (score >= 3) or unfilled FVG beyond the entry area
   double best = 0, bd = DBL_MAX; string bt = "";
   int nlist = (d == -1) ? g_nsup : g_nres;
   for(int q = 0; q < nlist; q++)
     {
      int zi = (d == -1) ? g_sup[q] : g_res[q];
      double edge = (d == -1) ? g_z[zi].hi : g_z[zi].lo;
      if(Score(zi) >= 3 && Beyond(edge, nearEdge, d) && MathAbs(edge - e) < bd)
        { bd = MathAbs(edge - e); best = edge; bt = g_z[zi].name + " (" + IntegerToString(Score(zi)) + ")"; }
     }
   for(int q = 0; q < g_nfvg; q++)
     {
      double edge = (d == -1) ? g_fvg[q].hi : g_fvg[q].lo;
      if(!g_fvg[q].filled && Beyond(edge, nearEdge, d) && MathAbs(edge - e) < bd)
        { bd = MathAbs(edge - e); best = edge; bt = g_fvg[q].tf + " unfilled FVG"; }
     }
   if(bd < DBL_MAX) { p.tp1 = best; p.tp1b = bt; }
   // TP2: opposite liquidity, else last H4 extreme
   double refPx = (p.tp1 != 0) ? p.tp1 : e;
   bd = DBL_MAX;
   int want = (d == -1) ? -1 : 1;
   for(int q = 0; q < g_nliq; q++)
      if(g_liq[q].kind == want && !g_liq[q].swept && Beyond(g_liq[q].price, refPx, d) && MathAbs(g_liq[q].price - e) < bd)
        { bd = MathAbs(g_liq[q].price - e); best = g_liq[q].price; bt = g_liq[q].tf + (want == -1 ? " equal lows" : " equal highs"); }
   int xi = LastSwingIdx(TH4, want, 0);
   if(xi >= 0 && Beyond(TH4.sw[xi].price, refPx, d) && MathAbs(TH4.sw[xi].price - e) < bd)
     { bd = MathAbs(TH4.sw[xi].price - e); best = TH4.sw[xi].price; bt = "H4 swing extreme (liquidity)"; }
   if(bd < DBL_MAX) { p.tp2 = best; p.tp2b = bt; }
   // TP3: wave-v projection(s), else nearest Fibonacci extension beyond TP2
   refPx = (p.tp2 != 0) ? p.tp2 : refPx;
   if(g_ew.valid && g_ew.hasW5)
     {
      double s = 0; int c = 0;
      if(Beyond(g_ew.w5a, refPx, d)) { s += g_ew.w5a; c++; }
      if(Beyond(g_ew.w5b, refPx, d)) { s += g_ew.w5b; c++; }
      if(c > 0) { p.tp3 = s / c; p.tp3b = "wave-v projection"; }
     }
   if(p.tp3 == 0)
     {
      bd = DBL_MAX;
      for(int i = 0; i < g_nlv; i++)
         if(g_lv[i].method == M_FIB && StringFind(g_lv[i].label, "ext") >= 0 && Beyond(g_lv[i].lo, refPx, d) && MathAbs(g_lv[i].lo - refPx) < bd)
           { bd = MathAbs(g_lv[i].lo - refPx); p.tp3 = g_lv[i].lo; p.tp3b = "Fibonacci extension"; }
     }
   if(p.tp2 != 0 && p.sl != 0) p.rr = MathAbs(e - p.tp2) / MathAbs(p.sl - e);
  }

void PlanA(int d, string trig, int ntrig)
  {
   PlanReset(g_pa, d == -1 ? "Plan A sell pullback" : "Plan A buy pullback");
   if(d == 0 || !g_hasDR) return;
   double r = g_drHi - g_drLo;
   double o0, o1;
   if(d == -1) { o0 = g_drLo + InpOTELow * r; o1 = g_drLo + InpOTEHigh * r; }
   else        { o0 = g_drHi - InpOTEHigh * r; o1 = g_drHi - InpOTELow * r; }
   double pos = (g_price - g_drLo) / r * 100;
   AddCond(g_pa, "inside OTE", g_price >= o0 && g_price <= o1, "OTE " + F5(o0) + "-" + F5(o1) + ", price at " + DoubleToString(pos, 1) + "%");
   int kz = -1;
   for(int i = 0; i < g_nz; i++)
     {
      if(Score(i) < InpKeyScore || g_z[i].hi < o0 || g_z[i].lo > o1) continue;
      if(kz < 0 || Score(i) > Score(kz) ||
         (Score(i) == Score(kz) && MathAbs((g_z[i].lo + g_z[i].hi) / 2 - g_price) < MathAbs((g_z[kz].lo + g_z[kz].hi) / 2 - g_price)))
         kz = i;
     }
   AddCond(g_pa, "OTE overlaps key zone", kz >= 0, kz >= 0 ? (g_z[kz].name + " score " + IntegerToString(Score(kz)) + " " + Methods(kz)) : "no key zone in OTE");
   double eq = (g_drHi + g_drLo) / 2;
   AddCond(g_pa, d == -1 ? "premium (above EQ)" : "discount (below EQ)", d == -1 ? g_price > eq : g_price < eq, "EQ " + F5(eq));
   if(g_ew.valid) AddCond(g_pa, "inside EW invalidation", d == -1 ? g_price < g_ew.inval : g_price > g_ew.inval, "invalidation " + F5(g_ew.inval));
   else AddCond(g_pa, "inside EW invalidation", true, "count invalid - not used");
   double lvl = 0; string stxt = "";
   bool sw = SweptLiquidity(d, lvl, stxt);
   AddCond(g_pa, "liquidity swept", sw, stxt);
   if(kz < 0) return;
   double lo = MathMax(g_z[kz].lo, o0), hi = MathMin(g_z[kz].hi, o1);
   if(hi - lo < 3 * g_pip) { lo = g_z[kz].lo; hi = g_z[kz].hi; }
   g_pa.available = true; g_pa.zlo = lo; g_pa.zhi = hi; g_pa.entry = (lo + hi) / 2;
   double farEdge = (d == -1) ? hi : lo;
   double base = 0, bdist = DBL_MAX; string basis = "";
   if(g_ob.ok && g_ob.dir == d && !g_ob.invalid)
     {
      double dist = (d == -1) ? g_ob.hi : g_ob.lo;
      if(Beyond(dist, farEdge, -d)) { base = dist; bdist = MathAbs(dist - farEdge); basis = "H4 OB distal " + F5(dist); }
     }
   int want = (d == -1) ? 1 : -1;
   for(int s = TH4.nsw - 1; s >= 0; s--)
      if(TH4.sw[s].kind == want && Beyond(TH4.sw[s].price, farEdge, -d))
        {
         if(MathAbs(TH4.sw[s].price - farEdge) < bdist) { base = TH4.sw[s].price; bdist = MathAbs(base - farEdge); basis = "last H4 swing " + F5(base); }
         break;
        }
   if(bdist == DBL_MAX) { base = farEdge; basis = "entry-zone edge"; }
   double buf = SLBuffer();
   g_pa.sl = base - d * buf;
   g_pa.slb = basis + " + " + F1(Pips(buf)) + "p buffer";
   Targets(g_pa, d);
   g_pa.ntrig = ntrig; g_pa.trig = trig;
   double lc = TH1.r[TH1.n - 1].close;
   g_pa.cancelled = (d == -1) ? lc > hi : lc < lo;
  }

void PlanB(int d, string trig, int ntrig)
  {
   PlanReset(g_pb, d == -1 ? "Plan B sell breakdown" : "Plan B buy breakout");
   if(d == 0) return;
   int k = (d == -1) ? -1 : 1;
   int pi = LastSwingIdx(TH1, k, 0), pj = LastSwingIdx(TH1, k, 1);
   double level = 0; string basis = ""; bool have = false;
   // pivot must be a higher low (sells) / lower high (buys)
   if(pi >= 0 && pj >= 0 && (TH1.sw[pi].price - TH1.sw[pj].price) * d < 0)
     {
      double lv = TH1.sw[pi].price;
      for(int i = TH1.sw[pi].idx + 1; i < TH1.n; i++)
         if((TH1.r[i].close - lv) * d > 0) { level = lv; basis = "H1 close through " + F5(lv); have = true; break; }
     }
   if(!have)
     {
      TLine tl[]; bool wdg;
      int nt = Trendlines(TH1, tl, wdg);
      for(int i = 0; i < nt; i++)
         if(tl[i].kind == k && Sign(tl[i].slope) == -d && tl[i].broken) { level = tl[i].now; basis = "H1 trendline broken"; have = true; }
     }
   AddCond(g_pb, "H1 close through structure", have, have ? basis : "no H1 break yet");
   if(!have) return;
   double a1 = TH1.atr[TH1.n - 1];
   AddCond(g_pb, "retest within 0.3 ATR", MathAbs(g_price - level) <= InpRetestATR * a1, F1(Pips(MathAbs(g_price - level))) + "p vs " + F1(Pips(InpRetestATR * a1)) + "p");
   g_pb.available = true; g_pb.zlo = level; g_pb.zhi = level; g_pb.entry = level;
   int oi = LastSwingIdx(TH1, -k, 0);
   double base = oi >= 0 ? TH1.sw[oi].price : level;
   double buf = SLBuffer();
   g_pb.sl = base - d * buf;
   g_pb.slb = "last H1 swing " + F5(base) + " + " + F1(Pips(buf)) + "p buffer";
   Targets(g_pb, d);
   g_pb.ntrig = ntrig; g_pb.trig = trig;
  }

//+------------------------------------------------------------------+
//| Step 5 sizing + guard                                            |
//+------------------------------------------------------------------+
double TickValue() { return SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE); }
double TickSize()  { return SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE); }
double PnL(int dir, double vol, double from, double to) { return dir * (to - from) / TickSize() * TickValue() * vol; }

double MarginPerLot(double price, int dir)
  {
   double m = 0;
   if(OrderCalcMargin(dir > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, _Symbol, 1.0, price, m) && m > 0) return m;
   long lev = AccountInfoInteger(ACCOUNT_LEVERAGE);
   double cs = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_CONTRACT_SIZE);
   return lev > 0 ? cs * price / lev : 0;
  }

bool Between(double x, double a, double b) { return x >= MathMin(a, b) && x <= MathMax(a, b); }

void Step5(Plan &p, int d)
  {
   g_hasGuard = true;
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   double slp = Pips(MathAbs(p.sl - p.entry));
   double pv = TickValue() * g_pip / TickSize();
   double risk = eq * InpRiskPct / 100.0;
   double vstep = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP), vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), vmax = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   g_lotsRaw = (slp > 0 && pv > 0) ? risk / (slp * pv) : 0;
   g_lots = MathFloor(g_lotsRaw / vstep + 1e-9) * vstep;
   string note = "";
   if(g_lots < vmin) { note = "min lot exceeds risk; "; g_lots = 0; }
   g_lots = MathMin(g_lots, vmax);
   double newLots = g_lots > 0 ? g_lots : vmin;
   // --- guard: simulate price moving to the new order's stop
   double sim = p.sl, cur = g_price, dEq = 0, margin = AccountInfoDouble(ACCOUNT_MARGIN), openRisk = 0, kSlope = 0;
   string why = "";
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      int dir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      double vol = PositionGetDouble(POSITION_VOLUME), op = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      if(sym != _Symbol)
        {
         if(sl > 0)
           {
            double pr = 0;
            double px = dir > 0 ? SymbolInfoDouble(sym, SYMBOL_BID) : SymbolInfoDouble(sym, SYMBOL_ASK);
            if(OrderCalcProfit(dir > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, sym, vol, px, sl, pr)) openRisk += MathMax(-pr, 0);
           }
         continue;
        }
      kSlope += dir * vol * TickValue() / TickSize();
      if(sl == 0) why += "#" + IntegerToString((long)tk) + " has no SL; ";
      else openRisk += MathMax(-PnL(dir, vol, cur, sl), 0);
      double mPos = MarginPerLot(op, dir) * vol;
      double exitPx = 0;
      if(sl > 0 && Between(sl, cur, sim)) exitPx = sl;
      if(tp > 0 && Between(tp, cur, sim) && (exitPx == 0 || MathAbs(tp - cur) < MathAbs(exitPx - cur))) exitPx = tp;
      if(exitPx != 0) { dEq += PnL(dir, vol, cur, exitPx); margin -= mPos; }
      else dEq += PnL(dir, vol, cur, sim);
     }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(tk == 0 || OrderGetString(ORDER_SYMBOL) != _Symbol) continue;
      ENUM_ORDER_TYPE ot = (ENUM_ORDER_TYPE)OrderGetInteger(ORDER_TYPE);
      int dir = (ot == ORDER_TYPE_BUY_LIMIT || ot == ORDER_TYPE_BUY_STOP || ot == ORDER_TYPE_BUY_STOP_LIMIT) ? 1 : -1;
      double vol = OrderGetDouble(ORDER_VOLUME_CURRENT), op = OrderGetDouble(ORDER_PRICE_OPEN), sl = OrderGetDouble(ORDER_SL);
      if(sl > 0) openRisk += MathMax(-PnL(dir, vol, op, sl), 0); else why += "order #" + IntegerToString((long)tk) + " has no SL; ";
      if(!Between(op, cur, sim)) continue;
      if(sl > 0 && Between(sl, op, sim)) dEq += PnL(dir, vol, op, sl);
      else { dEq += PnL(dir, vol, op, sim); margin += MarginPerLot(op, dir) * vol; }
     }
   double newPnl = PnL(d, newLots, p.entry, sim);
   dEq += newPnl;
   margin += MarginPerLot(p.entry, d) * newLots;
   openRisk += MathMax(-newPnl, 0);
   g_projEq = eq + dEq;
   g_projMargin = margin;
   g_projML = margin > 0 ? g_projEq / margin * 100 : 1e9;
   double so = AccountInfoDouble(ACCOUNT_MARGIN_SO_SO);
   bool pct = (AccountInfoInteger(ACCOUNT_MARGIN_SO_MODE) == ACCOUNT_STOPOUT_MODE_PERCENT);
   if(pct && g_projML < InpStopoutMult * so) why += "margin level " + DoubleToString(g_projML, 0) + "% < " + DoubleToString(InpStopoutMult * so, 0) + "%; ";
   if(!pct && g_projEq < InpStopoutMult * so) why += "projected equity below " + DoubleToString(InpStopoutMult, 0) + "x stop-out; ";
   if(g_projEq <= 0) why += "equity wiped before the stop; ";
   g_openRiskPct = eq > 0 ? openRisk / eq * 100 : 999;
   if(g_openRiskPct > InpMaxOpenRiskPct) why += "open risk " + DoubleToString(g_openRiskPct, 1) + "% > " + DoubleToString(InpMaxOpenRiskPct, 0) + "%; ";
   double m0 = AccountInfoDouble(ACCOUNT_MARGIN);
   g_soPrice = (kSlope != 0 && pct && m0 > 0) ? cur + (so / 100.0 * m0 - eq) / kSlope : 0;
   g_guardPass = (why == "");
   g_guardTxt = g_guardPass ? "PASS" : "BLOCK: " + why;
   if(note != "") g_guardTxt += " (" + note + ")";
  }

//+------------------------------------------------------------------+
//| main recalculation                                               |
//+------------------------------------------------------------------+
bool Recalc()
  {
   if(!LoadTF(TW1, PERIOD_W1, "W1", 150, 20)) return false;
   if(!LoadTF(TD1, PERIOD_D1, "D1", 400, 60)) return false;
   if(!LoadTF(TH4, PERIOD_H4, "H4", 600, 120)) return false;
   if(!LoadTF(TH1, PERIOD_H1, "H1", 600, 120)) return false;
   if(!LoadTF(TM15, PERIOD_M15, "M15", 300, 60)) return false;
   if(!LoadTF(TM5, PERIOD_M5, "M5", 300, 60)) return false;
   MqlTick tk;
   if(!SymbolInfoTick(_Symbol, tk) || tk.bid <= 0) return false;
   g_bid = tk.bid; g_ask = tk.ask;
   g_price = (g_bid + g_ask) / 2;
   g_spread = Pips(g_ask - g_bid);

   // Step 1
   g_bias = (TD1.trend == TH4.trend && TD1.trend != 0) ? TD1.trend : 0;
   Elliott(TH4, g_bias, g_ew, true);
   g_step[1] = (g_bias != 0);
   g_stepTxt[1] = g_bias == 0 ? ("D1 " + TD1.label + " vs H4 " + TH4.label + ": no agreement")
                  : ("bias " + (g_bias < 0 ? "SELL" : "BUY") + "; EW " + g_ew.state + (g_ew.valid ? ", inval " + F5(g_ew.inval) : ""));
   // Step 2
   BuildLevels();
   int nkr = 0, nks = 0;
   for(int i = 0; i < g_nres; i++) if(Score(g_res[i]) >= InpKeyScore) nkr++;
   for(int i = 0; i < g_nsup; i++) if(Score(g_sup[i]) >= InpKeyScore) nks++;
   bool tradeSide = (g_bias == -1 && nkr > 0) || (g_bias == 1 && nks > 0);
   bool room = true; string roomTxt = "no opposite key zone";
   int ol = (g_bias == -1) ? g_nsup : g_nres;
   for(int q = 0; q < ol; q++)
     {
      int zi = (g_bias == -1) ? g_sup[q] : g_res[q];
      if(Score(zi) < InpKeyScore) continue;
      double dist = MathAbs(g_price - (g_bias == -1 ? g_z[zi].hi : g_z[zi].lo));
      room = dist >= TH4.atr[TH4.n - 1];
      roomTxt = "opp key " + g_z[zi].name + " " + DoubleToString(Pips(dist), 0) + "p away";
      break;
     }
   g_step[2] = g_bias != 0 && tradeSide && room;
   g_stepTxt[2] = IntegerToString(nkr) + " key R / " + IntegerToString(nks) + " key S; " + roomTxt;
   // Step 3
   Momentum();
   double ctrl = g_bias == -1 ? g_sellPct : (g_bias == 1 ? g_buyPct : 0);
   g_step[3] = g_bias != 0 && ctrl >= InpControlPct;
   g_stepTxt[3] = "Seller% " + DoubleToString(g_sellPct, 0) + " (" + DoubleToString(g_sellPts, 0) + " pts) / Buyer% " + DoubleToString(g_buyPct, 0) + " (" + DoubleToString(g_buyPts, 0) + " pts)";
   // Step 4
   string trig = ""; int ntrig = 0;
   double swLvl = 0; string swTxt = "";
   if(g_bias != 0)
     {
      SweptLiquidity(g_bias, swLvl, swTxt);
      ntrig += Triggers(TM15, g_bias, swLvl, trig);
      ntrig += Triggers(TM5, g_bias, swLvl, trig);
     }
   PlanA(g_bias, trig, ntrig);
   PlanB(g_bias, trig, ntrig);
   // Plan A by default; Plan B when it is armed and Plan A is not (price never reached the A zone)
   if(Armed(g_pa)) g_chosen = 1;
   else if(Armed(g_pb)) g_chosen = 2;
   else g_chosen = g_pa.available ? 1 : (g_pb.available ? 2 : 0);
   Plan p;
   if(g_chosen == 1) p = g_pa;
   if(g_chosen == 2) p = g_pb;
   bool spreadOk = g_spread <= InpMaxSpreadPips;
   if(g_chosen == 0) { g_step[4] = false; g_stepTxt[4] = "no plan available"; }
   else
     {
      g_step[4] = Armed(p) && p.ntrig > 0 && p.rr >= InpMinRR && spreadOk && !p.cancelled;
      g_stepTxt[4] = p.name + (Armed(p) ? " ARMED" : " not armed") + "; trigger " + (p.ntrig > 0 ? "YES" : "no") +
                     "; RR " + (p.tp2 == 0 ? "n/a (no TP2)" : DoubleToString(p.rr, 2)) + "; spread " + F1(g_spread) + (p.cancelled ? "; CANCELLED" : "");
     }
   // Step 5
   g_hasGuard = false; g_lots = 0;
   if(g_chosen != 0 && p.sl != 0)
     {
      Step5(p, g_bias);
      g_step[5] = g_guardPass && g_lots > 0;
      g_stepTxt[5] = "lots " + DoubleToString(g_lots, 2) + "; guard " + g_guardTxt;
     }
   else { g_step[5] = false; g_stepTxt[5] = "no plan to size"; }
   // verdict
   g_state = 0;
   string side = g_bias < 0 ? "SELL" : "BUY";
   if(!g_step[1]) g_verdict = "NO TRADE - Step 1: " + g_stepTxt[1];
   else if(!g_step[2]) g_verdict = "NO TRADE - Step 2: " + g_stepTxt[2];
   else if(!g_step[3]) g_verdict = "NO TRADE - Step 3: " + g_stepTxt[3];
   else if(g_hasGuard && !g_guardPass) g_verdict = "NO TRADE - Step 5 guard BLOCK";
   else if(!g_step[4])
     {
      if(g_chosen != 0 && Armed(p) && p.ntrig == 0) { g_verdict = "ARMED " + side + " - wait M5/M15 trigger in " + F5(p.zlo) + "-" + F5(p.zhi); g_state = 1; }
      else g_verdict = "WAIT - Step 4: " + g_stepTxt[4];
     }
   else if(!g_step[5]) g_verdict = "NO TRADE - Step 5: " + g_stepTxt[5];
   else
     {
      g_state = 2;
      g_verdict = side + " " + DoubleToString(g_lots, 2) + " @ " + F5(p.entry) + " SL " + F5(p.sl) + " TP2 " + F5(p.tp2) + " RR " + DoubleToString(p.rr, 2);
     }
   if(InpAlerts && g_state > 0 && g_state != g_lastAlertState) Alert("StructureWave_SMC ", _Symbol, ": ", g_verdict);
   g_lastAlertState = g_state;
   Draw();
   g_ready = true;
   return true;
  }

//+------------------------------------------------------------------+
//| drawing                                                          |
//+------------------------------------------------------------------+
void Rect(string nm, datetime t1, double p1, datetime t2, double p2, color c, bool fill)
  {
   string n = PFX + nm;
   ObjectCreate(0, n, OBJ_RECTANGLE, 0, t1, p1, t2, p2);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectSetInteger(0, n, OBJPROP_FILL, fill);
   ObjectSetInteger(0, n, OBJPROP_BACK, true);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
  }

void Seg(string nm, datetime t1, double p1, datetime t2, double p2, color c, ENUM_LINE_STYLE st, int w, string tip)
  {
   string n = PFX + nm;
   ObjectCreate(0, n, OBJ_TREND, 0, t1, p1, t2, p2);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectSetInteger(0, n, OBJPROP_STYLE, st);
   ObjectSetInteger(0, n, OBJPROP_WIDTH, w);
   ObjectSetInteger(0, n, OBJPROP_RAY_RIGHT, false);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
   ObjectSetString(0, n, OBJPROP_TOOLTIP, tip);
  }

void Txt(string nm, datetime t, double p, string s, color c, int sz, ENUM_ANCHOR_POINT an)
  {
   string n = PFX + nm;
   ObjectCreate(0, n, OBJ_TEXT, 0, t, p);
   ObjectSetString(0, n, OBJPROP_TEXT, s);
   ObjectSetString(0, n, OBJPROP_FONT, "Arial");
   ObjectSetInteger(0, n, OBJPROP_FONTSIZE, sz);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectSetInteger(0, n, OBJPROP_ANCHOR, an);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
  }

int g_row = 0;
void Line(string s, color c, bool bold = false)
  {
   int width = 62;
   while(StringLen(s) > width)
     {
      LabelRow(StringSubstr(s, 0, width), c, bold);
      s = "    " + StringSubstr(s, width);
     }
   LabelRow(s, c, bold);
  }

void LabelRow(string s, color c, bool bold)
  {
   string n = PFX + "panel_" + IntegerToString(g_row);
   ObjectCreate(0, n, OBJ_LABEL, 0, 0, 0);
   ObjectSetInteger(0, n, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, n, OBJPROP_XDISTANCE, InpPanelX + 6);
   ObjectSetInteger(0, n, OBJPROP_YDISTANCE, InpPanelY + 6 + g_row * 14);
   ObjectSetString(0, n, OBJPROP_TEXT, s);
   ObjectSetString(0, n, OBJPROP_FONT, bold ? "Arial Black" : "Consolas");
   ObjectSetInteger(0, n, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
   g_row++;
  }

void Draw()
  {
   ObjectsDeleteAll(0, PFX);
   if(TH4.n < 2) return;
   int s0 = MathMax(0, TH4.n - InpHistoryBarsH4);
   datetime tStart = TH4.r[s0].time;
   datetime tNow = TH4.r[TH4.n - 1].time + PeriodSeconds(PERIOD_H4);
   datetime tEnd = tNow + PeriodSeconds(PERIOD_H4) * InpFutureBarsH4;
   // zones
   for(int i = 0; i < g_nz; i++)
     {
      int sc = Score(i);
      if(sc < InpZoneMinScore) continue;
      bool res = (g_z[i].lo + g_z[i].hi) / 2 > g_price;
      color c = res ? (sc >= 5 ? C'255,170,170' : (sc >= 4 ? C'255,205,205' : C'255,232,232'))
                    : (sc >= 5 ? C'165,200,255' : (sc >= 4 ? C'200,222,255' : C'230,240,255'));
      double hi = MathMax(g_z[i].hi, g_z[i].lo + 0.6 * g_pip);
      Rect("zone" + IntegerToString(i), tStart, g_z[i].lo, tEnd, hi, c, true);
      Txt("zonelbl" + IntegerToString(i), tEnd, (g_z[i].lo + hi) / 2, g_z[i].name + " (" + IntegerToString(sc) + ") " + Methods(i),
          res ? clrFireBrick : clrRoyalBlue, 7, ANCHOR_RIGHT);
      ObjectSetString(0, PFX + "zone" + IntegerToString(i), OBJPROP_TOOLTIP, g_z[i].items);
     }
   // dealing range + OTE
   if(g_hasDR)
     {
      double eq = (g_drHi + g_drLo) / 2;
      Seg("eq", tStart, eq, tEnd, eq, clrDimGray, STYLE_DASH, 1, "EQ 50%");
      Txt("eqlbl", tStart, eq, "EQ " + F5(eq), clrDimGray, 7, ANCHOR_LEFT_LOWER);
      if(g_bias != 0)
        {
         double r = g_drHi - g_drLo, o0, o1;
         if(g_bias == -1) { o0 = g_drLo + InpOTELow * r; o1 = g_drLo + InpOTEHigh * r; }
         else { o0 = g_drHi - InpOTEHigh * r; o1 = g_drHi - InpOTELow * r; }
         Rect("ote", tStart, o0, tEnd, o1, clrDarkOrange, false);
         Txt("otelbl", tStart, o1, "OTE 62-79%", clrDarkOrange, 7, ANCHOR_LEFT_LOWER);
        }
     }
   // swings H4
   for(int s = 0; s < TH4.nsw; s++)
     {
      if(TH4.sw[s].idx < s0) continue;
      string n = "sw" + IntegerToString(s);
      Txt(n, TH4.r[TH4.sw[s].idx].time, TH4.sw[s].price, TH4.sw[s].kind > 0 ? "v" : "^", clrBlack, 8,
          TH4.sw[s].kind > 0 ? ANCHOR_LOWER : ANCHOR_UPPER);
     }
   // BOS / CHoCH
   if(TH4.bosIdx >= 0)
      Seg("bos", TH4.r[MathMax(0, TH4.bosIdx - 10)].time, TH4.bosLevel, tNow, TH4.bosLevel, clrGray, STYLE_DOT, 1, "H4 BOS");
   if(TH4.chochLevel > 0)
     {
      Seg("choch", tStart, TH4.chochLevel, tEnd, TH4.chochLevel, clrMagenta, STYLE_DASHDOT, 1, "H4 CHoCH");
      Txt("chochlbl", tStart, TH4.chochLevel, "H4 CHoCH " + F5(TH4.chochLevel), clrMagenta, 7, ANCHOR_LEFT_LOWER);
     }
   // Elliott
   if(g_ew.has)
     {
      string lab[7] = {"0", "i", "ii", "iii", "iv", "v", "a"};
      for(int j = 0; j < g_ew.npts; j++)
        {
         datetime tj = TH4.r[g_ew.pts[j].idx].time;
         Txt("ew" + IntegerToString(j), tj, g_ew.pts[j].price, lab[j], g_ew.valid ? clrPurple : clrGray, 10,
             g_ew.pts[j].kind > 0 ? ANCHOR_LOWER : ANCHOR_UPPER);
         if(j > 0)
            Seg("ewl" + IntegerToString(j), TH4.r[g_ew.pts[j - 1].idx].time, g_ew.pts[j - 1].price, tj, g_ew.pts[j].price,
                g_ew.valid ? clrPurple : clrGray, STYLE_SOLID, 1, "Elliott");
        }
      if(g_ew.valid)
        {
         Seg("ewinv", TH4.r[g_ew.pts[1].idx].time, g_ew.inval, tEnd, g_ew.inval, clrPurple, STYLE_DASHDOT, 1, "EW invalidation");
         Txt("ewinvlbl", tEnd, g_ew.inval, "EW invalidation " + F5(g_ew.inval), clrPurple, 7, ANCHOR_RIGHT_LOWER);
        }
     }
   // trendlines
   for(int i = 0; i < g_ntl; i++)
      Seg("tl" + IntegerToString(i), TH4.r[g_tl[i].i1].time, g_tl[i].p1, tNow, g_tl[i].now, clrSlateGray,
          g_tl[i].broken ? STYLE_DOT : STYLE_SOLID, g_tl[i].strong ? 2 : 1, g_tl[i].kind == 1 ? "H4 resistance TL" : "H4 support TL");
   // OB / FVG
   if(g_ob.ok)
     {
      Rect("ob", TH4.r[g_ob.idx].time, g_ob.lo, tEnd, g_ob.hi, C'215,200,190', true);
      Txt("oblbl", TH4.r[g_ob.idx].time, g_ob.dir == -1 ? g_ob.hi : g_ob.lo, "H4 OB", clrSienna, 7, ANCHOR_LEFT_LOWER);
     }
   // only the 4 unfilled H4 FVGs nearest to price, to keep the chart readable
   bool used[];
   ArrayResize(used, g_nfvg);
   ArrayInitialize(used, false);
   for(int pick = 0; pick < 4; pick++)
     {
      int bq = -1; double bdist = DBL_MAX;
      for(int q = 0; q < g_nfvg; q++)
        {
         if(used[q] || g_fvg[q].filled || g_fvg[q].tf != "H4" || g_fvg[q].idx < s0) continue;
         double dist = MathAbs((g_fvg[q].lo + g_fvg[q].hi) / 2 - g_price);
         if(dist < bdist) { bdist = dist; bq = q; }
        }
      if(bq < 0) break;
      used[bq] = true;
      Rect("fvg" + IntegerToString(bq), TH4.r[g_fvg[bq].idx - 2].time, g_fvg[bq].lo, tEnd, g_fvg[bq].hi, C'255,240,180', true);
      ObjectSetString(0, PFX + "fvg" + IntegerToString(bq), OBJPROP_TOOLTIP, (g_fvg[bq].dir < 0 ? "bearish" : "bullish") + " H4 FVG");
     }
   for(int q = 0; q < g_nliq; q++)
      if(!g_liq[q].swept)
         Seg("liq" + IntegerToString(q), tStart, g_liq[q].price, tEnd, g_liq[q].price, clrGoldenrod, STYLE_DOT, 1,
             g_liq[q].tf + (g_liq[q].kind == 1 ? " BSL equal highs" : " SSL equal lows"));
   // plan
   if(g_chosen != 0)
     {
      Plan p;
      if(g_chosen == 1) p = g_pa; else p = g_pb;
      Rect("plan", tNow, p.zlo, tEnd, MathMax(p.zhi, p.zlo + g_pip), clrOrange, true);
      Txt("planlbl", tNow, p.zhi, p.name, clrDarkOrange, 8, ANCHOR_LEFT_LOWER);
      if(p.sl != 0)  { Seg("sl", tNow, p.sl, tEnd, p.sl, clrRed, STYLE_SOLID, 2, "SL"); Txt("sllbl", tEnd, p.sl, "SL " + F5(p.sl), clrRed, 8, ANCHOR_RIGHT_LOWER); }
      if(p.tp1 != 0) { Seg("tp1", tNow, p.tp1, tEnd, p.tp1, clrGreen, STYLE_SOLID, 1, "TP1"); Txt("tp1lbl", tEnd, p.tp1, "TP1 " + F5(p.tp1), clrGreen, 8, ANCHOR_RIGHT_LOWER); }
      if(p.tp2 != 0) { Seg("tp2", tNow, p.tp2, tEnd, p.tp2, clrGreen, STYLE_SOLID, 2, "TP2"); Txt("tp2lbl", tEnd, p.tp2, "TP2 " + F5(p.tp2), clrGreen, 8, ANCHOR_RIGHT_LOWER); }
      if(p.tp3 != 0) { Seg("tp3", tNow, p.tp3, tEnd, p.tp3, clrDarkGreen, STYLE_DASH, 1, "TP3"); Txt("tp3lbl", tEnd, p.tp3, "TP3 " + F5(p.tp3), clrDarkGreen, 8, ANCHOR_RIGHT_LOWER); }
     }
   if(InpShowPanel) DrawPanel();
  }

void DrawPanel()
  {
   g_row = 0;
   string bg = PFX + "panel_bg";
   ObjectCreate(0, bg, OBJ_RECTANGLE_LABEL, 0, 0, 0);
   ObjectSetInteger(0, bg, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, bg, OBJPROP_XDISTANCE, InpPanelX);
   ObjectSetInteger(0, bg, OBJPROP_YDISTANCE, InpPanelY);
   ObjectSetInteger(0, bg, OBJPROP_XSIZE, 470);
   ObjectSetInteger(0, bg, OBJPROP_BGCOLOR, C'250,250,250');
   ObjectSetInteger(0, bg, OBJPROP_BORDER_TYPE, BORDER_FLAT);
   ObjectSetInteger(0, bg, OBJPROP_COLOR, clrSilver);
   ObjectSetInteger(0, bg, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, bg, OBJPROP_HIDDEN, true);
   ObjectSetInteger(0, bg, OBJPROP_BACK, false);
   Line("SOP Structure-Wave-SMC  " + _Symbol + "  bid " + F5(g_bid) + "  spread " + F1(g_spread) + "p", clrBlack, true);
   Line("W1 " + TW1.label + " | D1 " + TD1.label, clrDimGray);
   Line("H4 " + TH4.label + " | H1 " + TH1.label, clrDimGray);
   string nm[6] = {"", "1 Trend", "2 S/R", "3 Momentum", "4 Entry", "5 Size/Guard"};
   for(int k = 1; k <= 5; k++)
      Line((g_step[k] ? "[PASS] " : "[FAIL] ") + nm[k] + ": " + g_stepTxt[k], g_step[k] ? clrGreen : clrFireBrick);
   if(g_ew.has)
      Line("EW: " + g_ew.state + "  ii " + DoubleToString(g_ew.retr, 1) + "%  R0:" + (g_ew.r0 ? "ok" : "X") + " R1:" + (g_ew.r1 ? "ok" : "X") +
           " R2:" + (g_ew.r2 ? "ok" : "X") + " R3:" + (g_ew.r3 ? "ok" : "X") + "  " + g_ew.alt, clrPurple);
   Line("Seller% " + DoubleToString(g_sellPct, 0) + " = " + DoubleToString(g_sellPts, 0) + "/(" + DoubleToString(g_sellPts, 0) + "+" +
        DoubleToString(g_buyPts, 0) + ")x100   Buyer% " + DoubleToString(g_buyPct, 0), clrBlack, true);
   for(int i = 0; i < g_nv; i++)
      Line("  " + g_v[i].tf + " w" + IntegerToString(g_v[i].w) + " " + g_v[i].factor + ": " + SideTxt(g_v[i].side) + "  (" + g_v[i].detail + ")",
           g_v[i].side < 0 ? clrFireBrick : (g_v[i].side > 0 ? clrGreen : clrGray));
   if(g_chosen != 0)
     {
      Plan p;
      if(g_chosen == 1) p = g_pa; else p = g_pb;
      Line(p.name + "  zone " + F5(p.zlo) + "-" + F5(p.zhi), clrDarkOrange, true);
      for(int c = 0; c < p.ncond; c++) Line((p.cond[c] ? "  [x] " : "  [ ] ") + p.cname[c] + ": " + p.ctext[c], p.cond[c] ? clrGreen : clrFireBrick);
      Line("  SL " + F5(p.sl) + " (" + p.slb + ")", clrRed);
      Line("  TP1 " + F5(p.tp1) + " " + p.tp1b + " | TP2 " + F5(p.tp2) + " " + p.tp2b, clrGreen);
      Line("  TP3 " + F5(p.tp3) + " " + p.tp3b + " | RR(TP2) = " + DoubleToString(p.rr, 2), clrGreen);
      Line("  triggers: " + (p.ntrig > 0 ? p.trig : "none"), p.ntrig > 0 ? clrGreen : clrGray);
     }
   if(g_hasGuard)
     {
      Line("Lots = Eq x " + DoubleToString(InpRiskPct, 1) + "% / (SL pips x pip value) = " + DoubleToString(g_lotsRaw, 3) + " -> " + DoubleToString(g_lots, 2), clrBlack);
      Line("Guard: proj equity " + DoubleToString(g_projEq, 2) + "  ML " + DoubleToString(g_projML, 0) + "%  open risk " +
           DoubleToString(g_openRiskPct, 1) + "%" + (g_soPrice > 0 ? "  stop-out @" + F5(g_soPrice) : ""), g_guardPass ? clrGreen : clrFireBrick);
     }
   Line("VERDICT: " + g_verdict, g_state == 2 ? clrGreen : (g_state == 1 ? clrDarkOrange : clrFireBrick), true);
   ObjectSetInteger(0, bg, OBJPROP_YSIZE, 12 + g_row * 14);
  }
//+------------------------------------------------------------------+
