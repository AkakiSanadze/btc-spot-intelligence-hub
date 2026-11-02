"""
BTC Spot Intelligence Hub - Mathematical Indicators & Confluence Engine
Computes:
- EMA (20, 50, 200) across multiple timeframes (15m, 1h, 4h, 1d, 1w)
- RSI (14) & Multi-Timeframe RSI Bullish/Bearish Divergence Detection
- MACD (12, 26, 9)
- ATR (14) for dynamic Stop-Loss / Take-Profit sizing
- Bollinger Bands & Volatility Squeeze detection
- VWAP (Session Volume-Weighted Average Price)
- PDH/PDL (Previous Day High/Low) and PWH/PWL (Previous Week High/Low)
- Global Session Radar (Asia, London, US Wall Street ETF, Weekend)
- CME Friday Close Gap Detection ($ and %)
- Deterministic Intraday Confluence Score (-100 to +100)
- Deterministic Swing Confluence Score (-100 to +100)
"""

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from .database import get_active_rules


def calculate_ema(prices: List[float], period: int) -> List[float]:
    """Calculates Exponential Moving Average series."""
    if not prices:
        return []
    if len(prices) < period:
        avg = sum(prices) / len(prices)
        return [avg] * len(prices)

    multiplier = 2.0 / (period + 1.0)
    ema = [sum(prices[:period]) / period]
    for p in prices[period:]:
        ema.append((p - ema[-1]) * multiplier + ema[-1])

    pad = [ema[0]] * (period - 1)
    return pad + ema


def calculate_rsi_series(prices: List[float], period: int = 14) -> List[float]:
    """Calculates full Relative Strength Index (RSI) series for divergence detection."""
    if len(prices) < period + 1:
        return [50.0] * len(prices)

    gains = []
    losses = []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        gains.append(max(0.0, change))
        losses.append(max(0.0, -change))

    rsi_series = [50.0] * period
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    if avg_loss == 0:
        rsi_series.append(100.0)
    else:
        rs = avg_gain / avg_loss
        rsi_series.append(round(100.0 - (100.0 / (1.0 + rs)), 2))

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsi_series.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_series.append(round(100.0 - (100.0 / (1.0 + rs)), 2))

    return rsi_series


def calculate_rsi(prices: List[float], period: int = 14) -> float:
    """Calculates single latest Relative Strength Index (RSI)."""
    series = calculate_rsi_series(prices, period)
    return series[-1] if series else 50.0


def detect_rsi_divergence(candles: List[Dict[str, float]], period: int = 14) -> str:
    """
    Detects classical Regular Bullish and Bearish RSI divergences:
    - Regular Bullish: Price forms Lower Low while RSI forms Higher Low (Oversold reversal).
    - Regular Bearish: Price forms Higher High while RSI forms Lower High (Overbought exhaustion).
    """
    if len(candles) < 30:
        return "NONE"

    closes = [c["close"] for c in candles]
    lows = [c["low"] for c in candles]
    highs = [c["high"] for c in candles]
    rsi_series = calculate_rsi_series(closes, period)

    # Window 1: Recent 6 candles
    recent_low = min(lows[-6:])
    recent_low_idx = -6 + lows[-6:].index(recent_low)
    recent_rsi_at_low = rsi_series[recent_low_idx]

    # Window 2: Prior 22 candles
    prior_low = min(lows[-28:-6])
    prior_low_idx = -28 + lows[-28:-6].index(prior_low)
    prior_rsi_at_low = rsi_series[prior_low_idx]

    if recent_low < prior_low * 0.999 and recent_rsi_at_low > (prior_rsi_at_low + 2.0) and recent_rsi_at_low < 50.0:
        return "BULLISH_DIV"

    # Bearish check
    recent_high = max(highs[-6:])
    recent_high_idx = -6 + highs[-6:].index(recent_high)
    recent_rsi_at_high = rsi_series[recent_high_idx]

    prior_high = max(highs[-28:-6])
    prior_high_idx = -28 + highs[-28:-6].index(prior_high)
    prior_rsi_at_high = rsi_series[prior_high_idx]

    if recent_high > prior_high * 1.001 and recent_rsi_at_high < (prior_rsi_at_high - 2.0) and recent_rsi_at_high > 50.0:
        return "BEARISH_DIV"

    return "NONE"


def calculate_macd(prices: List[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Dict[str, float]:
    """Calculates MACD Line, Signal Line, and Histogram."""
    if len(prices) < slow + signal:
        return {"macd": 0.0, "signal": 0.0, "hist": 0.0}

    ema_fast = calculate_ema(prices, fast)
    ema_slow = calculate_ema(prices, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = calculate_ema(macd_line, signal)
    hist = macd_line[-1] - signal_line[-1]

    return {
        "macd": round(macd_line[-1], 2),
        "signal": round(signal_line[-1], 2),
        "hist": round(hist, 2)
    }


def calculate_atr(candles: List[Dict[str, float]], period: int = 14) -> float:
    """Calculates Average True Range (ATR)."""
    if len(candles) < period + 1:
        return round(candles[-1]["high"] - candles[-1]["low"], 2) if candles else 500.0

    tr_list = []
    for i in range(1, len(candles)):
        c = candles[i]
        prev_close = candles[i - 1]["close"]
        tr = max(
            c["high"] - c["low"],
            abs(c["high"] - prev_close),
            abs(c["low"] - prev_close)
        )
        tr_list.append(tr)

    atr = sum(tr_list[:period]) / period
    for tr in tr_list[period:]:
        atr = (atr * (period - 1) + tr) / period

    return round(atr, 2)


def calculate_bollinger_bands(prices: List[float], period: int = 20, mult: float = 2.0) -> Dict[str, float]:
    """Calculates Bollinger Bands and Squeeze flag."""
    if len(prices) < period:
        p = prices[-1] if prices else 0.0
        return {"upper": p, "middle": p, "lower": p, "bandwidth_pct": 0.0, "squeeze": False}

    slice_prices = prices[-period:]
    middle = sum(slice_prices) / period
    variance = sum((x - middle) ** 2 for x in slice_prices) / period
    std_dev = math.sqrt(variance)

    upper = middle + (std_dev * mult)
    lower = middle - (std_dev * mult)
    bandwidth_pct = round(((upper - lower) / middle) * 100.0, 2) if middle > 0 else 0.0
    squeeze = bandwidth_pct < 2.5

    return {
        "upper": round(upper, 2),
        "middle": round(middle, 2),
        "lower": round(lower, 2),
        "bandwidth_pct": bandwidth_pct,
        "squeeze": squeeze
    }


def calculate_vwap(candles: List[Dict[str, float]]) -> float:
    """Calculates Volume Weighted Average Price (VWAP)."""
    if not candles:
        return 0.0
    cum_vol = 0.0
    cum_pv = 0.0
    for c in candles:
        typical_price = (c["high"] + c["low"] + c["close"]) / 3.0
        v = c["volume"]
        cum_pv += typical_price * v
        cum_vol += v
    return round(cum_pv / cum_vol, 2) if cum_vol > 0 else candles[-1]["close"]


def analyze_timeframe(candles: List[Dict[str, float]]) -> Dict[str, Any]:
    """Runs complete technical analysis for a specific timeframe candle series."""
    if not candles:
        return {}

    closes = [c["close"] for c in candles]
    current_price = closes[-1]

    ema20 = calculate_ema(closes, 20)[-1]
    ema50 = calculate_ema(closes, 50)[-1]
    ema200 = calculate_ema(closes, 200)[-1] if len(closes) >= 200 else ema50

    rsi = calculate_rsi(closes, 14)
    divergence = detect_rsi_divergence(candles, 14)
    macd = calculate_macd(closes)
    atr = calculate_atr(candles, 14)
    bb = calculate_bollinger_bands(closes, 20)
    vwap = calculate_vwap(candles[-30:])

    # Trend evaluation with proper hierarchy
    if current_price > ema20 > ema50:
        trend = "STRONG_BULLISH" if current_price > ema200 else "BULLISH"
    elif current_price < ema20 < ema50:
        trend = "STRONG_BEARISH" if current_price < ema200 else "BEARISH"
    elif current_price > ema50:
        trend = "BULLISH"
    elif current_price < ema50:
        trend = "BEARISH"
    else:
        trend = "CHOPPY_SIDEWAYS"

    return {
        "price": current_price,
        "trend": trend,
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "ema200": round(ema200, 2),
        "rsi": rsi,
        "divergence": divergence,
        "macd": macd,
        "atr": atr,
        "bollinger": bb,
        "vwap": vwap
    }


def get_session_and_cme_info(hourly_candles: List[Dict[str, float]], current_price: float) -> Dict[str, Any]:
    """
    Identifies the active global trading session and finds the most recent
    Friday 20:00/21:00 UTC CME Close price to detect active CME Gaps.
    """
    now = datetime.now(timezone.utc)
    hour = now.hour
    weekday = now.weekday()  # 0=Monday, 4=Friday, 5=Saturday, 6=Sunday

    if weekday >= 5:
        active_session = "WEEKEND_LOW_LIQUIDITY"
    elif 13 <= hour < 21:
        active_session = "US_WALL_STREET_ETF"
    elif 8 <= hour < 13:
        active_session = "LONDON_EU"
    else:
        active_session = "ASIA"

    # Scan hourly candles backwards to find last Friday 20:00 or 21:00 UTC
    cme_close = 0.0
    for c in reversed(hourly_candles):
        ts_sec = c["time"] / 1000.0
        dt = datetime.fromtimestamp(ts_sec, tz=timezone.utc)
        if dt.weekday() == 4 and dt.hour in (20, 21):
            cme_close = c["close"]
            break

    cme_gap_usd = 0.0
    cme_gap_pct = 0.0
    if cme_close > 0 and current_price > 0:
        cme_gap_usd = round(cme_close - current_price, 2)
        cme_gap_pct = round(((cme_close - current_price) / current_price) * 100.0, 2)

    return {
        "active_session": active_session,
        "cme_close": round(cme_close, 2),
        "cme_gap_usd": cme_gap_usd,
        "cme_gap_pct": cme_gap_pct
    }


def get_key_structural_levels(
    daily_candles: List[Dict[str, float]],
    weekly_candles: List[Dict[str, float]],
    hourly_candles: Optional[List[Dict[str, float]]] = None,
    current_price: float = 0.0
) -> Dict[str, Any]:
    """Computes PDH/PDL, PWH/PWL, Active Trading Session, and CME Gap level."""
    pdh = 0.0
    pdl = 0.0
    pwh = 0.0
    pwl = 0.0

    if len(daily_candles) >= 2:
        prev_day = daily_candles[-2]
        pdh = prev_day["high"]
        pdl = prev_day["low"]

    if len(weekly_candles) >= 2:
        prev_week = weekly_candles[-2]
        pwh = prev_week["high"]
        pwl = prev_week["low"]

    session_info = get_session_and_cme_info(hourly_candles or [], current_price) if hourly_candles else {
        "active_session": "UNKNOWN", "cme_close": 0.0, "cme_gap_usd": 0.0, "cme_gap_pct": 0.0
    }

    return {
        "pdh": round(pdh, 2),
        "pdl": round(pdl, 2),
        "pwh": round(pwh, 2),
        "pwl": round(pwl, 2),
        "active_session": session_info["active_session"],
        "cme_close": session_info["cme_close"],
        "cme_gap_usd": session_info["cme_gap_usd"],
        "cme_gap_pct": session_info["cme_gap_pct"]
    }


def compute_confluence_scores(
    tf_data: Dict[str, Dict[str, Any]],
    market_data: Dict[str, Any]
) -> Tuple[float, float, Dict[str, Any]]:
    """
    Computes Deterministic Intraday (-100 to +100) and Swing (-100 to +100) scores
    incorporating:
    - Multi-TF Trend & RSI Divergences
    - Coinbase Premium Regime
    - Perp Funding, OI 24h Delta % & Leverage Flush State
    - Bitcoin Hash Ribbons & Difficulty Adjustment
    - Stablecoin 7d Flow & Macro Dollar (DXY) Regime
    """
    rules = {r["rule_key"]: json.loads(r["value_json"]) for r in get_active_rules()}
    intraday_weights = rules.get("intraday_weights", {
        "ema_trend": 20, "rsi_momentum": 15, "macd_divergence": 15,
        "orderbook_imbalance": 20, "coinbase_premium": 15, "taker_cvd": 15
    })
    swing_weights = rules.get("swing_weights", {
        "daily_weekly_trend": 25, "coinbase_premium_regime": 20,
        "funding_oi_divergence": 20, "onchain_mempool_activity": 15,
        "stablecoin_liquidity": 10, "fear_greed_contrarian": 10
    })

    # --- 1. INTRADAY SCORE CALCULATION (-100 to +100) ---
    intra_score = 0.0

    # Trend component (15m + 1h)
    tf15m = tf_data.get("15m", {})
    tf1h = tf_data.get("1h", {})
    trend_val = 0.0
    if "BULLISH" in tf15m.get("trend", "") and "BULLISH" in tf1h.get("trend", ""):
        trend_val = 1.0
    elif "BEARISH" in tf15m.get("trend", "") and "BEARISH" in tf1h.get("trend", ""):
        trend_val = -1.0
    elif "BULLISH" in tf15m.get("trend", ""):
        trend_val = 0.5
    elif "BEARISH" in tf15m.get("trend", ""):
        trend_val = -0.5
    intra_score += trend_val * intraday_weights.get("ema_trend", 20)

    # RSI & Divergence component (15m + 1h)
    rsi15m = tf15m.get("rsi", 50)
    rsi_val = 0.0
    if 45 <= rsi15m <= 65:
        rsi_val = 0.5
    elif rsi15m < 30:
        rsi_val = 0.8
    elif rsi15m > 70:
        rsi_val = -0.8

    # Apply bonus/penalty for RSI Divergence
    if tf15m.get("divergence") == "BULLISH_DIV" or tf1h.get("divergence") == "BULLISH_DIV":
        rsi_val += 0.5
    elif tf15m.get("divergence") == "BEARISH_DIV" or tf1h.get("divergence") == "BEARISH_DIV":
        rsi_val -= 0.5
    intra_score += max(-1.0, min(1.0, rsi_val)) * intraday_weights.get("rsi_momentum", 15)

    # MACD component (15m histogram)
    macd15m = tf15m.get("macd", {})
    hist = macd15m.get("hist", 0.0)
    macd_val = 1.0 if hist > 0 else (-1.0 if hist < 0 else 0.0)
    intra_score += macd_val * intraday_weights.get("macd_divergence", 15)

    # Orderbook imbalance
    imbalance = market_data.get("orderbook", {}).get("imbalance", 0.0)
    intra_score += imbalance * intraday_weights.get("orderbook_imbalance", 20)

    # Coinbase premium
    cb_prem = market_data.get("coinbase", {}).get("coinbase_premium_pct", 0.0)
    cb_val = max(-1.0, min(1.0, cb_prem / 0.05))
    intra_score += cb_val * intraday_weights.get("coinbase_premium", 15)

    # Taker CVD ratio
    taker_ratio = market_data.get("spot", {}).get("taker_buy_ratio", 0.50)
    taker_val = max(-1.0, min(1.0, (taker_ratio - 0.50) * 5.0))
    intra_score += taker_val * intraday_weights.get("taker_cvd", 15)

    # Leverage state adjustment
    leverage_state = market_data.get("perps", {}).get("leverage_state", "")
    if leverage_state == "LEVERAGE_FLUSH_COMPLETED":
        intra_score += 6.0
    elif leverage_state == "OVERLEVERAGED_PUMP_RISK":
        intra_score -= 6.0

    # --- 2. SWING SCORE CALCULATION (-100 to +100) ---
    swing_score = 0.0

    # Daily & Weekly trend (4h, 1d, 1w)
    tf4h = tf_data.get("4h", {})
    tf1d = tf_data.get("1d", {})
    tf1w = tf_data.get("1w", {})

    htf_bull_count = sum(1 for tf in [tf4h, tf1d, tf1w] if "BULLISH" in tf.get("trend", ""))
    htf_bear_count = sum(1 for tf in [tf4h, tf1d, tf1w] if "BEARISH" in tf.get("trend", ""))
    htf_val = (htf_bull_count - htf_bear_count) / 3.0

    # Apply 4h/1D RSI Divergence to HTF trend
    if tf4h.get("divergence") == "BULLISH_DIV" or tf1d.get("divergence") == "BULLISH_DIV":
        htf_val += 0.3
    elif tf4h.get("divergence") == "BEARISH_DIV" or tf1d.get("divergence") == "BEARISH_DIV":
        htf_val -= 0.3
    swing_score += max(-1.0, min(1.0, htf_val)) * swing_weights.get("daily_weekly_trend", 25)

    # Coinbase premium regime
    swing_score += cb_val * swing_weights.get("coinbase_premium_regime", 20)

    # Funding & OI divergence
    funding_pct = market_data.get("perps", {}).get("funding_rate_pct", 0.0)
    if funding_pct <= 0.0:
        funding_val = 1.0
    elif funding_pct < 0.015:
        funding_val = 0.5
    elif funding_pct > 0.035:
        funding_val = -1.0
    else:
        funding_val = 0.0
    if leverage_state == "LEVERAGE_FLUSH_COMPLETED":
        funding_val = min(1.0, funding_val + 0.3)
    swing_score += funding_val * swing_weights.get("funding_oi_divergence", 20)

    # Hash Ribbons & On-chain Mempool activity
    hash_ribbon = market_data.get("onchain", {}).get("hash_ribbon_state", "BULLISH_EXPANSION")
    if hash_ribbon == "RECOVERY_BUY_SIGNAL":
        ribbon_val = 1.0
    elif hash_ribbon == "BULLISH_EXPANSION":
        ribbon_val = 0.5
    else:  # MINER_CAPITULATION
        ribbon_val = -0.8
    swing_score += ribbon_val * swing_weights.get("onchain_mempool_activity", 15)

    # Stablecoin Liquidity (7d Net Flow)
    stable_flow = market_data.get("onchain", {}).get("stablecoin_delta_7d_pct", 0.0)
    stable_val = 1.0 if stable_flow > 0.3 else (-1.0 if stable_flow < -0.3 else 0.0)
    swing_score += stable_val * swing_weights.get("stablecoin_liquidity", 10)

    # Fear & Greed contrarian signal
    fng = market_data.get("onchain", {}).get("fear_greed_val", 50)
    if fng <= 25:
        fng_val = 1.0
    elif fng <= 45:
        fng_val = 0.5
    elif fng >= 75:
        fng_val = -1.0
    else:
        fng_val = 0.0

    # Macro DXY Dollar adjustment
    macro_regime = market_data.get("macro", {}).get("macro_regime", "")
    if macro_regime == "WEAK_DOLLAR_TAILWIND":
        fng_val = min(1.0, fng_val + 0.2)
    elif macro_regime == "STRONG_DOLLAR_HEADWIND":
        fng_val = max(-1.0, fng_val - 0.2)

    swing_score += fng_val * swing_weights.get("fear_greed_contrarian", 10)

    # Clamp scores
    intra_score = round(max(-100.0, min(100.0, intra_score)), 1)
    swing_score = round(max(-100.0, min(100.0, swing_score)), 1)

    details = {
        "intraday": {
            "score": intra_score,
            "bias": "BULLISH" if intra_score >= 35 else ("BEARISH" if intra_score <= -35 else "NEUTRAL"),
            "components": {
                "trend": round(trend_val, 2),
                "rsi": round(rsi_val, 2),
                "macd": round(macd_val, 2),
                "imbalance": round(imbalance, 2),
                "coinbase_prem": round(cb_val, 2),
                "taker": round(taker_val, 2)
            }
        },
        "swing": {
            "score": swing_score,
            "bias": "BULLISH" if swing_score >= 35 else ("BEARISH" if swing_score <= -35 else "NEUTRAL"),
            "components": {
                "htf_trend": round(htf_val, 2),
                "coinbase_regime": round(cb_val, 2),
                "funding_regime": round(funding_val, 2),
                "hash_ribbon": round(ribbon_val, 2),
                "stablecoin_flow": round(stable_val, 2),
                "fear_greed": round(fng_val, 2)
            }
        }
    }

    return intra_score, swing_score, details


if __name__ == "__main__":
    from .market_data import get_btc_full_market_data, get_klines
    print("Testing upgraded indicators.py...")
    market = get_btc_full_market_data()
    tf_data = {
        "15m": analyze_timeframe(get_klines("15m", 250)),
        "1h": analyze_timeframe(get_klines("1h", 250)),
        "4h": analyze_timeframe(get_klines("4h", 250)),
        "1d": analyze_timeframe(get_klines("1d", 250)),
        "1w": analyze_timeframe(get_klines("1w", 250)),
    }
    levels = get_key_structural_levels(get_klines("1d", 10), get_klines("1w", 10), get_klines("1h", 120), market["spot"]["price"])
    intra, swing, details = compute_confluence_scores(tf_data, market)
    print(f"Intraday Score: {intra} | Swing Score: {swing}")
    for tf in ["15m", "1h", "4h", "1d", "1w"]:
        print(f"[{tf:>3}] Trend: {tf_data[tf]['trend']} | RSI: {tf_data[tf]['rsi']} | Div: {tf_data[tf]['divergence']}")
    print(f"Session: {levels['active_session']} | CME Close: ${levels['cme_close']:,.0f} (Gap: {levels['cme_gap_pct']:+.2f}%)")
