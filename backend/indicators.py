"""
BTC Spot Intelligence Hub - Mathematical Indicators & Confluence Engine
Computes:
- EMA (20, 50, 200) across multiple timeframes (15m, 1h, 4h, 1d, 1w)
- RSI (14)
- MACD (12, 26, 9)
- ATR (14) for dynamic Stop-Loss / Take-Profit sizing
- Bollinger Bands & Volatility Squeeze detection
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
    if len(prices) < period:
        return [prices[-1]] * len(prices) if prices else []
    multiplier = 2.0 / (period + 1.0)
    ema = [sum(prices[:period]) / period]
    for p in prices[period:]:
        ema.append((p - ema[-1]) * multiplier + ema[-1])
    # Pad beginning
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
        return candles[-1]["high"] - candles[-1]["low"] if candles else 500.0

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

    # Volatility squeeze indicator (bandwidth compressed to low percentile)
    squeeze = bandwidth_pct < 2.5

    return {
        "upper": round(upper, 2),
        "middle": round(middle, 2),
        "lower": round(lower, 2),
        "bandwidth_pct": bandwidth_pct,
        "squeeze": squeeze
    }


def analyze_timeframe(candles: List[Dict[str, float]]) -> Dict[str, Any]:
    """Runs complete technical analysis for a specific timeframe candle series."""
    if not candles:
        return {}

    closes = [c["close"] for c in candles]
    current_price = closes[-1]

    ema20 = calculate_ema(closes, 20)[-1]
    ema50 = calculate_ema(closes, 50)[-1]
    ema200 = calculate_ema(closes, 200)[-1] if len(closes) >= 200 else calculate_ema(closes, len(closes))[-1]

    rsi = calculate_rsi(closes, 14)
    macd = calculate_macd(closes)
    atr = calculate_atr(candles, 14)
    bb = calculate_bollinger_bands(closes, 20)

    # Trend evaluation
    if current_price > ema20 > ema50:
        trend = "STRONG_BULLISH"
    elif current_price > ema50:
        trend = "BULLISH"
    elif current_price < ema20 < ema50:
        trend = "STRONG_BEARISH"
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
        "bollinger": bb
    }


def compute_confluence_scores(
    tf_data: Dict[str, Dict[str, Any]],
    market_data: Dict[str, Any]
) -> Tuple[float, float, Dict[str, Any]]:
    """
    Computes Deterministic Intraday (-100 to +100) and Swing (-100 to +100) scores
    using weights from dynamic strategy_rules in the database.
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
    if tf15m.get("trend") in ["STRONG_BULLISH", "BULLISH"] and tf1h.get("trend") in ["STRONG_BULLISH", "BULLISH"]:
        trend_val = 1.0
    elif tf15m.get("trend") in ["STRONG_BEARISH", "BEARISH"] and tf1h.get("trend") in ["STRONG_BEARISH", "BEARISH"]:
        trend_val = -1.0
    intra_score += trend_val * intraday_weights.get("ema_trend", 20)

    # RSI component (15m + 1h)
    rsi15m = tf15m.get("rsi", 50)
    rsi_val = 0.0
    if 45 <= rsi15m <= 65:  # Bullish healthy momentum zone
        rsi_val = 0.5
    elif rsi15m < 30:  # Oversold rebound potential
        rsi_val = 0.8
    elif rsi15m > 70:  # Overbought exhaustion risk
        rsi_val = -0.8
    intra_score += rsi_val * intraday_weights.get("rsi_momentum", 15)

    # MACD component (15m histogram)
    macd15m = tf15m.get("macd", {})
    hist = macd15m.get("hist", 0.0)
    macd_val = 1.0 if hist > 0 else (-1.0 if hist < 0 else 0.0)
    intra_score += macd_val * intraday_weights.get("macd_divergence", 15)

    # Orderbook imbalance
    imbalance = market_data.get("orderbook", {}).get("imbalance", 0.0)  # -1.0 to +1.0
    intra_score += imbalance * intraday_weights.get("orderbook_imbalance", 20)

    # Coinbase premium
    cb_prem = market_data.get("coinbase", {}).get("coinbase_premium_pct", 0.0)
    cb_val = max(-1.0, min(1.0, cb_prem / 0.05))
    intra_score += cb_val * intraday_weights.get("coinbase_premium", 15)

    # Taker CVD ratio
    taker_ratio = market_data.get("spot", {}).get("taker_buy_ratio", 0.5)
    taker_val = (taker_ratio - 0.5) * 4.0  # e.g. 0.55 -> +0.20, 0.45 -> -0.20
    taker_val = max(-1.0, min(1.0, taker_val))
    intra_score += taker_val * intraday_weights.get("taker_cvd", 15)

    # --- 2. SWING SCORE CALCULATION (-100 to +100) ---
    swing_score = 0.0

    # Daily & Weekly trend (4h, 1d, 1w)
    tf4h = tf_data.get("4h", {})
    tf1d = tf_data.get("1d", {})
    tf1w = tf_data.get("1w", {})

    htf_bull_count = sum(1 for tf in [tf4h, tf1d, tf1w] if tf.get("trend") in ["STRONG_BULLISH", "BULLISH"])
    htf_bear_count = sum(1 for tf in [tf4h, tf1d, tf1w] if tf.get("trend") in ["STRONG_BEARISH", "BEARISH"])
    htf_val = (htf_bull_count - htf_bear_count) / 3.0
    swing_score += htf_val * swing_weights.get("daily_weekly_trend", 25)

    # Coinbase premium regime
    swing_score += cb_val * swing_weights.get("coinbase_premium_regime", 20)

    # Funding & OI divergence (Spot loves neutral or negative funding, hates overheated longs)
    funding_pct = market_data.get("perps", {}).get("funding_rate_pct", 0.0)
    if funding_pct <= 0.0:  # Shorts trapped, great for spot longs
        funding_val = 1.0
    elif funding_pct < 0.015:  # Healthy
        funding_val = 0.5
    elif funding_pct > 0.035:  # Overheated longs, flush imminent
        funding_val = -1.0
    else:
        funding_val = 0.0
    swing_score += funding_val * swing_weights.get("funding_oi_divergence", 20)

    # On-chain Mempool activity (healthy network usage = +1, dormant = 0)
    fastest_fee = market_data.get("onchain", {}).get("mempool_fastest_fee", 2.0)
    mempool_val = 0.5 if fastest_fee >= 5 else 0.0
    swing_score += mempool_val * swing_weights.get("onchain_mempool_activity", 15)

    # Fear & Greed contrarian signal
    fng = market_data.get("onchain", {}).get("fear_greed_val", 50)
    if fng <= 25:  # Extreme Fear -> Historically best swing buy zone
        fng_val = 1.0
    elif fng <= 45:  # Fear
        fng_val = 0.5
    elif fng >= 75:  # Extreme Greed -> Trim spot profits
        fng_val = -1.0
    else:
        fng_val = 0.0
    swing_score += fng_val * swing_weights.get("fear_greed_contrarian", 10)

    # Clamp scores between -100.0 and +100.0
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
                "fear_greed": round(fng_val, 2)
            }
        }
    }

    return intra_score, swing_score, details


if __name__ == "__main__":
    from .market_data import get_btc_full_market_data, get_klines
    print("Testing Indicators & Confluence Engine...")
    market = get_btc_full_market_data()
    tf_data = {
        "15m": analyze_timeframe(get_klines("15m", 50)),
        "1h": analyze_timeframe(get_klines("1h", 50)),
        "4h": analyze_timeframe(get_klines("4h", 50)),
        "1d": analyze_timeframe(get_klines("1d", 50)),
        "1w": analyze_timeframe(get_klines("1w", 50)),
    }
    intra, swing, details = compute_confluence_scores(tf_data, market)
    print(f"Intraday Confluence Score: {intra} / 100 ({details['intraday']['bias']})")
    print(f"Swing Confluence Score: {swing} / 100 ({details['swing']['bias']})")
    print(f"15m Trend: {tf_data['15m'].get('trend')}, RSI: {tf_data['15m'].get('rsi')}, ATR: ${tf_data['15m'].get('atr')}")
    print(f"1D Trend: {tf_data['1d'].get('trend')}, RSI: {tf_data['1d'].get('rsi')}, ATR: ${tf_data['1d'].get('atr')}")
