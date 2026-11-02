"""
BTC Spot Intelligence Hub - Market Data Aggregator
100% Free, Zero-Key Public APIs for:
- Binance Spot (Price, 24h stats, Taker Volume)
- Coinbase Spot (Price, Coinbase Premium Index %)
- Binance Perps (Funding Rate, Open Interest)
- Binance Orderbook (Bid/Ask Imbalance & Liquidity Walls)
- Mempool.space (BTC On-Chain Transaction Fees & Backlog)
- Alternative.me (Crypto Fear & Greed Index)
- Cointelegraph / RSS (BTC News & Catalysts)
- Multi-Timeframe Klines (15m, 1h, 4h, 1d, 1w)
"""

import json
import logging
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# SSL Context for HTTPS calls without verification friction
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# In-memory short-term cache to prevent excessive API polling
_CACHE: Dict[str, Tuple[float, Any]] = {}
CACHE_TTL_SECONDS = 15  # 15 seconds cache for live quotes; 60 seconds for klines


def _fetch_json(url: str, timeout: int = 6) -> Optional[Any]:
    now = time.time()
    if url in _CACHE and (now - _CACHE[url][0]) < CACHE_TTL_SECONDS:
        return _CACHE[url][1]

    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, context=_SSL_CTX, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
            _CACHE[url] = (now, data)
            return data
    except Exception as e:
        logger.warning(f"Failed fetching {url}: {e}")
        # Return cached even if stale
        if url in _CACHE:
            return _CACHE[url][1]
        return None


def get_binance_spot_data() -> Dict[str, Any]:
    """Fetches Binance BTC/USDT price and 24h stats."""
    ticker_24h = _fetch_json("https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT") or {}
    price = float(ticker_24h.get("lastPrice", 0.0))
    volume_btc = float(ticker_24h.get("volume", 0.0))
    quote_volume_usd = float(ticker_24h.get("quoteVolume", 0.0))
    price_change_pct_24h = float(ticker_24h.get("priceChangePercent", 0.0))
    high_24h = float(ticker_24h.get("highPrice", 0.0))
    low_24h = float(ticker_24h.get("lowPrice", 0.0))

    # Taker buy base asset volume
    taker_buy_btc = float(ticker_24h.get("takerBuyBaseAssetVolume", 0.0))
    taker_buy_ratio = round(taker_buy_btc / volume_btc, 4) if volume_btc > 0 else 0.50

    return {
        "price": price,
        "volume_btc_24h": round(volume_btc, 2),
        "quote_volume_usd_24h": round(quote_volume_usd, 2),
        "price_change_pct_24h": price_change_pct_24h,
        "high_24h": high_24h,
        "low_24h": low_24h,
        "taker_buy_ratio": taker_buy_ratio,  # > 0.50 means takers are net aggressive buyers
    }


def get_coinbase_premium(binance_price: float) -> Dict[str, Any]:
    """
    Computes Coinbase Premium Index %:
    Premium % = ((Coinbase BTC/USD - Binance BTC/USDT) / Binance) * 100
    Institutional US Spot flows indicator.
    """
    cb_data = _fetch_json("https://api.coinbase.com/v2/prices/BTC-USD/spot") or {}
    cb_price = 0.0
    try:
        cb_price = float(cb_data.get("data", {}).get("amount", 0.0))
    except (ValueError, TypeError):
        pass

    if cb_price <= 0.0 or binance_price <= 0.0:
        return {"coinbase_price": binance_price, "coinbase_premium_pct": 0.0, "regime": "NEUTRAL"}

    premium_pct = round(((cb_price - binance_price) / binance_price) * 100.0, 4)
    if premium_pct >= 0.04:
        regime = "STRONG_US_INSTITUTIONAL_BUYING"
    elif premium_pct > 0.01:
        regime = "MODERATE_US_BID"
    elif premium_pct <= -0.04:
        regime = "STRONG_US_SELLING"
    elif premium_pct < -0.01:
        regime = "MODERATE_US_DISCOUNT"
    else:
        regime = "NEUTRAL"

    return {
        "coinbase_price": cb_price,
        "coinbase_premium_pct": premium_pct,
        "regime": regime
    }


def get_binance_perps_data() -> Dict[str, Any]:
    """Fetches Binance BTCUSDT perpetual funding rate and open interest."""
    premium_data = _fetch_json("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=BTCUSDT") or {}
    oi_data = _fetch_json("https://fapi.binance.com/fapi/v1/openInterest?symbol=BTCUSDT") or {}

    funding_rate_raw = float(premium_data.get("lastFundingRate", 0.0))
    funding_rate_pct = round(funding_rate_raw * 100.0, 4)  # e.g. 0.0100%
    mark_price = float(premium_data.get("markPrice", 0.0))
    open_interest_btc = float(oi_data.get("openInterest", 0.0))
    open_interest_usd = round(open_interest_btc * mark_price, 2)

    if funding_rate_pct > 0.035:
        funding_state = "OVERHEATED_LONGS"
    elif funding_rate_pct > 0.01:
        funding_state = "BULLISH_BIAS"
    elif funding_rate_pct < -0.01:
        funding_state = "SHORT_HEAVY_SQUEEZE_RISK"
    elif funding_rate_pct <= 0.0:
        funding_state = "CLEAN_RESET"
    else:
        funding_state = "NORMAL"

    return {
        "funding_rate_pct": funding_rate_pct,
        "mark_price": mark_price,
        "open_interest_btc": round(open_interest_btc, 2),
        "open_interest_usd": open_interest_usd,
        "funding_state": funding_state
    }


def get_orderbook_liquidity(current_price: float) -> Dict[str, Any]:
    """
    Parses top 100 bids and asks to find:
    - Orderbook Imbalance ratio (-1.0 = heavy asks, +1.0 = heavy bids)
    - Key Bid Walls (largest buy orders within 5% of price)
    - Key Ask Walls (largest sell orders within 5% of price)
    """
    depth = _fetch_json("https://api.binance.com/api/v3/depth?symbol=BTCUSDT&limit=100") or {}
    raw_bids = depth.get("bids", [])
    raw_asks = depth.get("asks", [])

    if not raw_bids or not raw_asks or current_price <= 0:
        return {
            "imbalance": 0.0,
            "total_bid_btc": 0.0,
            "total_ask_btc": 0.0,
            "major_bid_wall": None,
            "major_ask_wall": None,
            "walls": []
        }

    bids = [(float(p), float(q)) for p, q in raw_bids]
    asks = [(float(p), float(q)) for p, q in raw_asks]

    # Filter within +- 5% of current price
    valid_bids = [(p, q) for p, q in bids if p >= current_price * 0.95]
    valid_asks = [(p, q) for p, q in asks if p <= current_price * 1.05]

    total_bid_btc = sum(q for _, q in valid_bids)
    total_ask_btc = sum(q for _, q in valid_asks)

    # Imbalance metric: (bids - asks) / (bids + asks)
    total_vol = total_bid_btc + total_ask_btc
    imbalance = round((total_bid_btc - total_ask_btc) / total_vol, 3) if total_vol > 0 else 0.0

    # Major walls (sort by BTC size)
    sorted_bids = sorted(valid_bids, key=lambda x: x[1], reverse=True)
    sorted_asks = sorted(valid_asks, key=lambda x: x[1], reverse=True)

    major_bid_wall = None
    if sorted_bids:
        b_p, b_q = sorted_bids[0]
        dist = round(((b_p - current_price) / current_price) * 100.0, 2)
        major_bid_wall = {"price": b_p, "size_btc": round(b_q, 2), "size_usd": round(b_p * b_q, 0), "distance_pct": dist}

    major_ask_wall = None
    if sorted_asks:
        a_p, a_q = sorted_asks[0]
        dist = round(((a_p - current_price) / current_price) * 100.0, 2)
        major_ask_wall = {"price": a_p, "size_btc": round(a_q, 2), "size_usd": round(a_p * a_q, 0), "distance_pct": dist}

    # Top 3 walls for display
    top_walls = []
    for b_p, b_q in sorted_bids[:3]:
        dist = round(((b_p - current_price) / current_price) * 100.0, 2)
        top_walls.append({"side": "BID_SUPPORT", "price": b_p, "size_btc": round(b_q, 1), "dist_pct": dist})
    for a_p, a_q in sorted_asks[:3]:
        dist = round(((a_p - current_price) / current_price) * 100.0, 2)
        top_walls.append({"side": "ASK_RESISTANCE", "price": a_p, "size_btc": round(a_q, 1), "dist_pct": dist})

    return {
        "imbalance": imbalance,
        "total_bid_btc": round(total_bid_btc, 1),
        "total_ask_btc": round(total_ask_btc, 1),
        "major_bid_wall": major_bid_wall,
        "major_ask_wall": major_ask_wall,
        "walls": top_walls
    }


def get_onchain_and_sentiment() -> Dict[str, Any]:
    """Fetches mempool.space fees and Alternative.me Fear & Greed index."""
    # Mempool fees
    mempool_fees = _fetch_json("https://mempool.space/api/v1/fees/recommended") or {}
    fastest_fee = float(mempool_fees.get("fastestFee", 2.0))
    half_hour_fee = float(mempool_fees.get("halfHourFee", 1.0))
    minimum_fee = float(mempool_fees.get("minimumFee", 1.0))

    # Fear and Greed
    fng_data = _fetch_json("https://api.alternative.me/fng/?limit=1") or {}
    fng_val = 50
    fng_label = "Neutral"
    try:
        item = fng_data.get("data", [{}])[0]
        fng_val = int(item.get("value", 50))
        fng_label = item.get("value_classification", "Neutral")
    except (IndexError, ValueError, TypeError):
        pass

    return {
        "mempool_fastest_fee": fastest_fee,
        "mempool_half_hour_fee": half_hour_fee,
        "mempool_minimum_fee": minimum_fee,
        "fear_greed_val": fng_val,
        "fear_greed_label": fng_label
    }


def get_recent_news(limit: int = 5) -> List[Dict[str, str]]:
    """Fetches top crypto headlines via Cointelegraph RSS."""
    req = urllib.request.Request("https://cointelegraph.com/rss", headers=HEADERS)
    news_items = []
    try:
        with urllib.request.urlopen(req, context=_SSL_CTX, timeout=6) as response:
            xml_data = response.read()
            root = ET.fromstring(xml_data)
            for item in root.findall(".//item")[:limit]:
                title = item.find("title").text if item.find("title") is not None else ""
                link = item.find("link").text if item.find("link") is not None else ""
                pub_date = item.find("pubDate").text if item.find("pubDate") is not None else ""

                # Quick sentiment hint
                lower = title.lower()
                sentiment = "NEUTRAL"
                if any(w in lower for w in ["soar", "surge", "ath", "inflow", "rally", "bull", "record", "gain"]):
                    sentiment = "BULLISH"
                elif any(w in lower for w in ["drop", "dump", "crash", "outflow", "hack", "ban", "loss", "plunge"]):
                    sentiment = "BEARISH"

                news_items.append({
                    "title": title.strip(),
                    "link": link.strip(),
                    "published": pub_date.strip()[:25],
                    "sentiment_hint": sentiment
                })
    except Exception as e:
        logger.warning(f"Failed fetching news RSS: {e}")
    return news_items


def get_klines(interval: str, limit: int = 100) -> List[Dict[str, float]]:
    """
    Fetches OHLCV candles from Binance.
    Intervals: '15m', '1h', '4h', '1d', '1w'
    """
    url = f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval={interval}&limit={limit}"
    raw = _fetch_json(url, timeout=8) or []
    candles = []
    for c in raw:
        # [open_time, open, high, low, close, volume, close_time, quote_asset_volume, trades, taker_buy_base, taker_buy_quote, ignore]
        try:
            candles.append({
                "time": int(c[0]),
                "open": float(c[1]),
                "high": float(c[2]),
                "low": float(c[3]),
                "close": float(c[4]),
                "volume": float(c[5]),
                "taker_buy_vol": float(c[9])
            })
        except (IndexError, ValueError):
            continue
    return candles


def get_btc_full_market_data() -> Dict[str, Any]:
    """Compiles the full 360-degree BTC dataset ready for indicator and AI analysis."""
    spot = get_binance_spot_data()
    btc_price = spot["price"]

    cb = get_coinbase_premium(btc_price)
    perps = get_binance_perps_data()
    ob = get_orderbook_liquidity(btc_price)
    onchain = get_onchain_and_sentiment()
    news = get_recent_news(limit=5)

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "spot": spot,
        "coinbase": cb,
        "perps": perps,
        "orderbook": ob,
        "onchain": onchain,
        "news": news
    }


if __name__ == "__main__":
    print("Testing get_btc_full_market_data()...")
    data = get_btc_full_market_data()
    print(f"BTC Spot Price: ${data['spot']['price']:,.2f}")
    print(f"Coinbase Premium: {data['coinbase']['coinbase_premium_pct']}% ({data['coinbase']['regime']})")
    print(f"Perp Funding Rate: {data['perps']['funding_rate_pct']}% ({data['perps']['funding_state']})")
    print(f"Orderbook Imbalance: {data['orderbook']['imbalance']} (Bids: {data['orderbook']['total_bid_btc']} BTC / Asks: {data['orderbook']['total_ask_btc']} BTC)")
    if data['orderbook']['major_bid_wall']:
        print(f"Major Bid Wall: ${data['orderbook']['major_bid_wall']['price']:,.0f} ({data['orderbook']['major_bid_wall']['size_btc']} BTC, {data['orderbook']['major_bid_wall']['distance_pct']}%)")
    print(f"Fear & Greed: {data['onchain']['fear_greed_val']} ({data['onchain']['fear_greed_label']})")
    print(f"Mempool Fastest Fee: {data['onchain']['mempool_fastest_fee']} sat/vB")
    print(f"News Headlines: {len(data['news'])} items fetched")
