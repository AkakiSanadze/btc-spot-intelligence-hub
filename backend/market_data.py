"""
BTC Spot Intelligence Hub - Market Data Aggregator
100% Free, Zero-Key Public APIs for:
- Binance Spot (Price, 24h stats, 24h Taker Buy Volume Ratio)
- Coinbase Spot (Price, Coinbase Premium Index %)
- Binance Perps (Funding Rate, Open Interest, Top Trader Long/Short Ratio)
- Binance Orderbook (Bid/Ask Imbalance & Grouped Liquidity Clusters)
- Mempool.space (BTC On-Chain Transaction Fees & Backlog)
- Alternative.me (Crypto Fear & Greed Index)
- DefiLlama (Stablecoin Liquidity & 7-day Flow)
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

# In-memory short-term cache
_CACHE: Dict[str, Tuple[float, Any]] = {}
CACHE_TTL_SECONDS = 15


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
        if url in _CACHE:
            return _CACHE[url][1]
        return None


def get_binance_spot_data() -> Dict[str, Any]:
    """Fetches Binance BTC/USDT price, 24h stats, and exact 24h Taker Buy ratio from 1h candles."""
    ticker_24h = _fetch_json("https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT") or {}
    price = float(ticker_24h.get("lastPrice", 0.0))
    volume_btc = float(ticker_24h.get("volume", 0.0))
    quote_volume_usd = float(ticker_24h.get("quoteVolume", 0.0))
    price_change_pct_24h = float(ticker_24h.get("priceChangePercent", 0.0))
    high_24h = float(ticker_24h.get("highPrice", 0.0))
    low_24h = float(ticker_24h.get("lowPrice", 0.0))

    # Calculate exact 24h taker buy ratio from the last 24 1h candles
    klines_24h = _fetch_json("https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1h&limit=24") or []
    tot_vol = 0.0
    tot_taker_buy = 0.0
    for c in klines_24h:
        try:
            tot_vol += float(c[5])
            tot_taker_buy += float(c[9])
        except (IndexError, ValueError):
            pass

    taker_buy_ratio = round(tot_taker_buy / tot_vol, 4) if tot_vol > 0 else 0.50

    return {
        "price": price,
        "volume_btc_24h": round(volume_btc, 2),
        "quote_volume_usd_24h": round(quote_volume_usd, 2),
        "price_change_pct_24h": price_change_pct_24h,
        "high_24h": high_24h,
        "low_24h": low_24h,
        "taker_buy_ratio": taker_buy_ratio,  # e.g. 0.52 = 52% aggressive buyers
        "taker_buy_btc_24h": round(tot_taker_buy, 1)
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
    """Fetches Binance BTCUSDT perpetual funding rate, open interest, and Top Trader L/S Ratio."""
    premium_data = _fetch_json("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=BTCUSDT") or {}
    oi_data = _fetch_json("https://fapi.binance.com/fapi/v1/openInterest?symbol=BTCUSDT") or {}
    ls_data = _fetch_json("https://fapi.binance.com/futures/data/topLongShortAccountRatio?symbol=BTCUSDT&period=1h&limit=1") or [{}]

    funding_rate_raw = float(premium_data.get("lastFundingRate", 0.0))
    funding_rate_pct = round(funding_rate_raw * 100.0, 4)
    mark_price = float(premium_data.get("markPrice", 0.0))
    open_interest_btc = float(oi_data.get("openInterest", 0.0))
    open_interest_usd = round(open_interest_btc * mark_price, 2)

    top_trader_ls_ratio = 1.0
    try:
        top_trader_ls_ratio = float(ls_data[0].get("longShortRatio", 1.0))
    except (IndexError, ValueError, TypeError):
        pass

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
        "top_trader_ls_ratio": top_trader_ls_ratio,
        "funding_state": funding_state
    }


def get_orderbook_liquidity(current_price: float) -> Dict[str, Any]:
    """
    Fetches 5,000 depth levels and aggregates orders into $100 price buckets
    to reveal TRUE institutional liquidity walls and imbalance across ±5%.
    """
    depth = _fetch_json("https://api.binance.com/api/v3/depth?symbol=BTCUSDT&limit=5000", timeout=8) or {}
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

    total_vol = total_bid_btc + total_ask_btc
    imbalance = round((total_bid_btc - total_ask_btc) / total_vol, 3) if total_vol > 0 else 0.0

    # Group into $100 buckets to find dense walls
    bid_buckets: Dict[int, float] = {}
    for p, q in valid_bids:
        bucket = int(p // 100) * 100
        bid_buckets[bucket] = bid_buckets.get(bucket, 0.0) + q

    ask_buckets: Dict[int, float] = {}
    for p, q in valid_asks:
        bucket = int(p // 100) * 100
        ask_buckets[bucket] = ask_buckets.get(bucket, 0.0) + q

    # Sort buckets by total accumulated BTC
    sorted_bid_clusters = sorted(bid_buckets.items(), key=lambda x: x[1], reverse=True)
    sorted_ask_clusters = sorted(ask_buckets.items(), key=lambda x: x[1], reverse=True)

    major_bid_wall = None
    if sorted_bid_clusters:
        p_b, q_b = sorted_bid_clusters[0]
        dist = round(((p_b - current_price) / current_price) * 100.0, 2)
        major_bid_wall = {"price": p_b, "size_btc": round(q_b, 1), "size_usd": round(p_b * q_b, 0), "distance_pct": dist}

    major_ask_wall = None
    if sorted_ask_clusters:
        p_a, q_a = sorted_ask_clusters[0]
        dist = round(((p_a - current_price) / current_price) * 100.0, 2)
        major_ask_wall = {"price": p_a, "size_btc": round(q_a, 1), "size_usd": round(p_a * q_a, 0), "distance_pct": dist}

    # Top 3 walls for display
    top_walls = []
    for p_b, q_b in sorted_bid_clusters[:3]:
        dist = round(((p_b - current_price) / current_price) * 100.0, 2)
        top_walls.append({"side": "BID_SUPPORT", "price": p_b, "size_btc": round(q_b, 1), "dist_pct": dist})
    for p_a, q_a in sorted_ask_clusters[:3]:
        dist = round(((p_a - current_price) / current_price) * 100.0, 2)
        top_walls.append({"side": "ASK_RESISTANCE", "price": p_a, "size_btc": round(q_a, 1), "dist_pct": dist})

    return {
        "imbalance": imbalance,
        "total_bid_btc": round(total_bid_btc, 1),
        "total_ask_btc": round(total_ask_btc, 1),
        "major_bid_wall": major_bid_wall,
        "major_ask_wall": major_ask_wall,
        "walls": top_walls
    }


def get_onchain_and_sentiment() -> Dict[str, Any]:
    """Fetches mempool.space fees, backlog, Alternative.me Fear & Greed, and DefiLlama Stablecoin flow."""
    # Mempool fees & backlog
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

    # DefiLlama Stablecoin Liquidity (7d Flow)
    stable_chart = _fetch_json("https://stablecoins.llama.fi/stablecoincharts/all", timeout=6) or []
    stable_mcap_usd = 0.0
    stable_delta_7d_pct = 0.0
    try:
        if len(stable_chart) >= 8:
            last = stable_chart[-1]
            prev_7d = stable_chart[-8]
            mcap_now = float(last.get("totalCirculatingUSD", {}).get("peggedUSD", 0.0))
            mcap_prev = float(prev_7d.get("totalCirculatingUSD", {}).get("peggedUSD", 0.0))
            if mcap_now > 0 and mcap_prev > 0:
                stable_mcap_usd = mcap_now
                stable_delta_7d_pct = round(((mcap_now - mcap_prev) / mcap_prev) * 100.0, 2)
    except Exception as e:
        logger.warning(f"Failed parsing DefiLlama stablecoin flow: {e}")

    return {
        "mempool_fastest_fee": fastest_fee,
        "mempool_half_hour_fee": half_hour_fee,
        "mempool_minimum_fee": minimum_fee,
        "fear_greed_val": fng_val,
        "fear_greed_label": fng_label,
        "stablecoin_mcap_usd": stable_mcap_usd,
        "stablecoin_delta_7d_pct": stable_delta_7d_pct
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


def get_klines(interval: str, limit: int = 250) -> List[Dict[str, float]]:
    """
    Fetches OHLCV candles from Binance.
    Default limit is 250 to ensure reliable EMA 20, 50, and 200 calculations.
    """
    url = f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval={interval}&limit={limit}"
    raw = _fetch_json(url, timeout=8) or []
    candles = []
    for c in raw:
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
    print("Testing updated market_data.py...")
    d = get_btc_full_market_data()
    print(f"BTC Spot Price: ${d['spot']['price']:,.2f}")
    print(f"24h Taker Buy Ratio: {d['spot']['taker_buy_ratio']*100:.2f}%")
    print(f"Top Trader L/S Ratio: {d['perps']['top_trader_ls_ratio']}")
    print(f"Orderbook Imbalance: {d['orderbook']['imbalance']}")
    if d['orderbook']['major_bid_wall']:
        print(f"Major Bid Support Wall: ${d['orderbook']['major_bid_wall']['price']:,.0f} ({d['orderbook']['major_bid_wall']['size_btc']} BTC, {d['orderbook']['major_bid_wall']['distance_pct']}%)")
    if d['orderbook']['major_ask_wall']:
        print(f"Major Ask Resistance Wall: ${d['orderbook']['major_ask_wall']['price']:,.0f} ({d['orderbook']['major_ask_wall']['size_btc']} BTC, {d['orderbook']['major_ask_wall']['distance_pct']}%)")
    print(f"Stablecoin Mcap: ${d['onchain']['stablecoin_mcap_usd']/1e9:.2f}B (7d Flow: {d['onchain']['stablecoin_delta_7d_pct']:+.2f}%)")
