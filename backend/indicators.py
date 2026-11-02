"""
BTC Spot Intelligence Hub - Mathematical Indicators & Confluence Engine
Computes:
- EMA (20, 50, 200) across multiple timeframes (15m, 1h, 4h, 1d, 1w)
- RSI (14)
- MACD (12, 26, 9)
- ATR (14) for dynamic Stop-Loss / Take-Profit sizing
- Bollinger Bands & Volatility Squeeze detection
- VWAP (Session Volume-Weighted Average Price)
- PDH/PDL (Previous Day High/Low) and PWH/PWL (Previous Week High/Low)
- Deterministic Intraday Confluence Score (-100 to +100)
- Deterministic Swing Confluence Score (-100 to +100)
"""

import json
import math
from typing import Any, Dict, List, Optional, Tuple
from .database import get_active_rules


def calculate_ema(prices: List[float], period: int) -> List[float]:
    """Calculates Exponential Moving Average series."""
    if not prices:
        return []
    if len(prices) < period:
        # Fallback to simple moving average or initial price
        avg = sum(prices) / len(prices)
        return [avg] * len(prices)

    multiplier = 2.0 / (period + 1.0)
    # Start with SMA of first period elements
    ema = [sum(prices[:period]) / period]
    for p in prices[period:]:
        ema.append((p - ema[-1]) * multiplier + ema[-1])

    # Pad the beginning so the length matches prices
    pad = [ema[0]] * (period - 1)
    return pad + ema


def calculate_rsi(prices: List[float], period: int = 14) -> float:
    """Calculates Relative Strength Index (RSI)."""
    if len(prices) < period + 1:
        return 50.0

    gains = []
    losses = []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        gains.append(max(0.0, change))
        losses.append(max(0.0, -change))

    # Wilder's Smoothing
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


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
    macd = calculate_macd(closes)
    atr = calculate_atr(candles, 14)
    bb = calculate_bollinger_bands(closes, 20)
    vwap = calculate_vwap(candles[-30:])  # recent session vwap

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
        "macd": macd,
        "atr": atr,
        "bollinger": bb,
        "vwap": vwap
    }


def get_key_structural_levels(daily_candles: List[Dict[str, float]], weekly_candles: List[Dict[str, float]]) -> Dict[str, float]:
    """Computes Previous Day High/Low (PDH/PDL) and Previous Week High/Low (PWH/PWL)."""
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

    return {
        "pdh": round(pdh, 2),
        "pdl": round(pdl, 2),
        "pwh": round(pwh, 2),
        "pwl": round(pwl, 2)
    }


def compute_confluence_scores(
    tf_data: Dict[str, Dict[str, Any]],
    market_data: Dict[str, Any]
) -> Tuple[float, float, Dict[str, Any]]:
    """
    Computes Deterministic Intraday (-100 to +100) and Swing (-100 to +100) scores
    using dynamic weights from strategy_rules.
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

    # RSI component (15m + 1h)
    rsi15m = tf15m.get("rsi", 50)
    rsi_val = 0.0
    if 45 <= rsi15m <= 65:
        rsi_val = 0.5
    elif rsi15m < 30:
        rsi_val = 0.8
    elif rsi15m > 70:
        rsi_val = -0.8
    intra_score += rsi_val * intraday_weights.get("rsi_momentum", 15)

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

    # Taker CVD ratio (Aggressive spot buyers)
    taker_ratio = market_data.get("spot", {}).get("taker_buy_ratio", 0.50)
    taker_val = max(-1.0, min(1.0, (taker_ratio - 0.50) * 5.0))  # 0.52 -> +0.10, 0.56 -> +0.30
    intra_score += taker_val * intraday_weights.get("taker_cvd", 15)

    # --- 2. SWING SCORE CALCULATION (-100 to +100) ---
    swing_score = 0.0

    # Daily & Weekly trend (4h, 1d, 1w)
    tf4h = tf_data.get("4h", {})
    tf1d = tf_data.get("1d", {})
    tf1w = tf_data.get("1w", {})

    htf_bull_count = sum(1 for tf in [tf4h, tf1d, tf1w] if "BULLISH" in tf.get("trend", ""))
    htf_bear_count = sum(1 for tf in [tf4h, tf1d, tf1w] if "BEARISH" in tf.get("trend", ""))
    htf_val = (htf_bull_count - htf_bear_count) / 3.0
    swing_score += htf_val * swing_weights.get("daily_weekly_trend", 25)

    # Coinbase premium regime
    swing_score += cb_val * swing_weights.get("coinbase_premium_regime", 20)

    # Funding & OI divergence (Spot loves neutral or negative funding, hates overheated longs)
    funding_pct = market_data.get("perps", {}).get("funding_rate_pct", 0.0)
    if funding_pct <= 0.0:
        funding_val = 1.0
    elif funding_pct < 0.015:
        funding_val = 0.5
    elif funding_pct > 0.035:
        funding_val = -1.0
    else:
        funding_val = 0.0
    swing_score += funding_val * swing_weights.get("funding_oi_divergence", 20)

    # On-chain Mempool activity
    fastest_fee = market_data.get("onchain", {}).get("mempool_fastest_fee", 2.0)
    mempool_val = 0.5 if fastest_fee >= 5 else 0.0
    swing_score += mempool_val * swing_weights.get("onchain_mempool_activity", 15)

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
                "mempool": round(mempool_val, 2),
                "stablecoin_flow": round(stable_val, 2),
                "fear_greed": round(fng_val, 2)
            }
        }
    }

    return intra_score, swing_score, details


if __name__ == "__main__":
    from .market_data import get_btc_full_market_data, get_klines
    print("Testing Updated Indicators & Confluence Engine...")
    market = get_btc_full_market_data()
    tf_data = {
        "15m": analyze_timeframe(get_klines("15m", 250)),
        "1h": analyze_timeframe(get_klines("1h", 250)),
        "4h": analyze_timeframe(get_klines("4h", 250)),
        "1d": analyze_timeframe(get_klines("1d", 250)),
        "1w": analyze_timeframe(get_klines("1w", 250)),
    }
    levels = get_key_structural_levels(get_klines("1d", 10), get_klines("1w", 10))
    intra, swing, details = compute_confluence_scores(tf_data, market)
    print(f"Intraday Confluence Score: {intra} / 100 ({details['intraday']['bias']})")
    print(f"Swing Confluence Score: {swing} / 100 ({details['swing']['bias']})")
    for tf in ["15m", "1h", "4h", "1d", "1w"]:
        d = tf_data[tf]
        print(f"[{tf:>3}] Trend: {d.get('trend')} | RSI: {d.get('rsi')} | VWAP: ${d.get('vwap')} | EMA20: ${d.get('ema20')} | EMA50: ${d.get('ema50')} | EMA200: ${d.get('ema200')}")
    print(f"Key Structural Levels: PDH: ${levels['pdh']}, PDL: ${levels['pdl']}, PWH: ${levels['pwh']}, PWL: ${levels['pwl']}")
