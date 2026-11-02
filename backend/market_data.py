"""
BTC Spot Intelligence Hub - Market Data Aggregator
100% Free, Zero-Key Public APIs for:
- Binance Spot (Price, 24h stats, 24h Taker Buy Volume Ratio)
- Coinbase Spot (Price, Coinbase Premium Index %)
- Binance Perps (Funding Rate, OI, 4h/24h OI Delta %, Perp-Spot Basis %, Top Trader L/S)
- Binance Orderbook (Bid/Ask Imbalance & Grouped Liquidity Clusters)
- Mempool.space (Fees, Hashrate EH/s, Hash Ribbons 30d/60d MA, Difficulty Adjustment)
- Alternative.me (Crypto Fear & Greed Index)
- DefiLlama (Stablecoin Liquidity & 7-day Flow)
- Macro & Cross-Asset (BTC Dominance %, Gold PAXG, ETH/BTC, DXY Dollar Proxy)
- Multi-Source RSS News Filter (Cointelegraph, CoinDesk)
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

# SSL Context for HTTPS calls without certificate friction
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
        "taker_buy_ratio": taker_buy_ratio,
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


def get_binance_perps_data(spot_price: float = 0.0) -> Dict[str, Any]:
    """
    Fetches Binance BTCUSDT perpetual data:
    - Funding Rate
    - Open Interest (OI) & Mark Price
    - 4h & 24h OI Delta %
    - Perp-to-Spot Basis % Spread
    - Leverage Flush Detection
    - Top Trader Long/Short Ratio
    """
    premium_data = _fetch_json("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=BTCUSDT") or {}
    oi_data = _fetch_json("https://fapi.binance.com/fapi/v1/openInterest?symbol=BTCUSDT") or {}
    ls_data = _fetch_json("https://fapi.binance.com/futures/data/topLongShortAccountRatio?symbol=BTCUSDT&period=1h&limit=1") or [{}]
    oi_hist = _fetch_json("https://fapi.binance.com/futures/data/openInterestHist?symbol=BTCUSDT&period=1h&limit=25") or []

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

    # Open Interest 4h & 24h Delta %
    oi_change_4h_pct = 0.0
    oi_change_24h_pct = 0.0
    try:
        if len(oi_hist) >= 5:
            oi_now = float(oi_hist[-1].get("sumOpenInterest", 0.0))
            oi_4h = float(oi_hist[-5].get("sumOpenInterest", 0.0))
            if oi_4h > 0:
                oi_change_4h_pct = round(((oi_now - oi_4h) / oi_4h) * 100.0, 2)
        if len(oi_hist) >= 24:
            oi_now = float(oi_hist[-1].get("sumOpenInterest", 0.0))
            oi_24h = float(oi_hist[0].get("sumOpenInterest", 0.0))
            if oi_24h > 0:
                oi_change_24h_pct = round(((oi_now - oi_24h) / oi_24h) * 100.0, 2)
    except Exception as e:
        logger.warning(f"Failed calculating OI delta: {e}")

    # Perp-to-Spot Basis % Spread
    perp_basis_pct = 0.0
    if spot_price > 0 and mark_price > 0:
        perp_basis_pct = round(((mark_price - spot_price) / spot_price) * 100.0, 4)

    # Leverage state determination
    if oi_change_24h_pct <= -3.0:
        leverage_state = "LEVERAGE_FLUSH_COMPLETED"
    elif oi_change_4h_pct >= 3.0 and funding_rate_pct > 0.02:
        leverage_state = "OVERLEVERAGED_PUMP_RISK"
    elif perp_basis_pct < -0.05:
        leverage_state = "PERP_DISCOUNT_BACKWARDATION"
    else:
        leverage_state = "NORMAL_POSITIONING"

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
        "oi_change_4h_pct": oi_change_4h_pct,
        "oi_change_24h_pct": oi_change_24h_pct,
        "perp_basis_pct": perp_basis_pct,
        "leverage_state": leverage_state,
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

    valid_bids = [(p, q) for p, q in bids if p >= current_price * 0.95]
    valid_asks = [(p, q) for p, q in asks if p <= current_price * 1.05]

    total_bid_btc = sum(q for _, q in valid_bids)
    total_ask_btc = sum(q for _, q in valid_asks)

    total_vol = total_bid_btc + total_ask_btc
    imbalance = round((total_bid_btc - total_ask_btc) / total_vol, 3) if total_vol > 0 else 0.0

    bid_buckets: Dict[int, float] = {}
    for p, q in valid_bids:
        bucket = int(p // 100) * 100
        bid_buckets[bucket] = bid_buckets.get(bucket, 0.0) + q

    ask_buckets: Dict[int, float] = {}
    for p, q in valid_asks:
        bucket = int(p // 100) * 100
        ask_buckets[bucket] = ask_buckets.get(bucket, 0.0) + q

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
    """
    Fetches:
    - mempool.space fees & recommended sat/vB
    - Bitcoin Hashrate (EH/s) & Hash Ribbons (30d vs 60d MA)
    - Mining Difficulty Adjustment estimate & blocks remaining
    - Alternative.me Fear & Greed Index
    - DefiLlama Stablecoin Liquidity & 7-day Flow
    """
    mempool_fees = _fetch_json("https://mempool.space/api/v1/fees/recommended") or {}
    fastest_fee = float(mempool_fees.get("fastestFee", 2.0))
    half_hour_fee = float(mempool_fees.get("halfHourFee", 1.0))
    minimum_fee = float(mempool_fees.get("minimumFee", 1.0))

    # Bitcoin Hashrate & Hash Ribbons (3m daily data)
    hr_data = _fetch_json("https://mempool.space/api/v1/mining/hashrate/3m", timeout=6) or {}
    cur_hr_eh = round(float(hr_data.get("currentHashrate", 0.0)) / 1e18, 1)
    raw_hashrates = [float(x.get("avgHashrate", 0.0)) / 1e18 for x in hr_data.get("hashrates", []) if "avgHashrate" in x]

    hashrate_ma30_eh = round(sum(raw_hashrates[-30:]) / 30.0, 1) if len(raw_hashrates) >= 30 else cur_hr_eh
    hashrate_ma60_eh = round(sum(raw_hashrates[-60:]) / 60.0, 1) if len(raw_hashrates) >= 60 else cur_hr_eh

    if hashrate_ma30_eh < hashrate_ma60_eh:
        hash_ribbon_state = "MINER_CAPITULATION"
    elif len(raw_hashrates) >= 67 and (sum(raw_hashrates[-37:-7]) / 30.0) < (sum(raw_hashrates[-67:-7]) / 60.0):
        hash_ribbon_state = "RECOVERY_BUY_SIGNAL"
    else:
        hash_ribbon_state = "BULLISH_EXPANSION"

    # Difficulty Adjustment
    diff_data = _fetch_json("https://mempool.space/api/v1/difficulty-adjustment", timeout=6) or {}
    difficulty_change_est_pct = round(float(diff_data.get("difficultyChange", 0.0)), 2)
    difficulty_remaining_blocks = int(diff_data.get("remainingBlocks", 0))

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
        "hashrate_eh": cur_hr_eh,
        "hashrate_ma30_eh": hashrate_ma30_eh,
        "hashrate_ma60_eh": hashrate_ma60_eh,
        "hash_ribbon_state": hash_ribbon_state,
        "difficulty_change_est_pct": difficulty_change_est_pct,
        "difficulty_remaining_blocks": difficulty_remaining_blocks,
        "fear_greed_val": fng_val,
        "fear_greed_label": fng_label,
        "stablecoin_mcap_usd": stable_mcap_usd,
        "stablecoin_delta_7d_pct": stable_delta_7d_pct
    }


def get_macro_and_cross_asset() -> Dict[str, Any]:
    """
    Fetches:
    - BTC Dominance % (CoinGecko Global)
    - Gold (PAXG/USDT) Price & 24h %
    - ETH/BTC Ratio & 24h %
    - DXY Dollar Index Proxy (-EUR/USDT 24h change)
    - Overall Macro Regime
    """
    # BTC Dominance
    cg_global = _fetch_json("https://api.coingecko.com/api/v3/global", timeout=5) or {}
    btc_dominance_pct = round(float(cg_global.get("data", {}).get("market_cap_percentage", {}).get("btc", 59.0)), 2)

    # Gold (PAXG)
    paxg_data = _fetch_json("https://api.binance.com/api/v3/ticker/24hr?symbol=PAXGUSDT", timeout=5) or {}
    gold_price = float(paxg_data.get("lastPrice", 0.0))
    gold_change_24h_pct = float(paxg_data.get("priceChangePercent", 0.0))

    # ETH/BTC Ratio
    ethbtc_data = _fetch_json("https://api.binance.com/api/v3/ticker/24hr?symbol=ETHBTC", timeout=5) or {}
    eth_btc_ratio = float(ethbtc_data.get("lastPrice", 0.0))
    eth_btc_change_24h_pct = float(ethbtc_data.get("priceChangePercent", 0.0))

    # DXY Proxy via EUR/USDT inverse
    eur_data = _fetch_json("https://api.binance.com/api/v3/ticker/24hr?symbol=EURUSDT", timeout=5) or {}
    eur_change_pct = float(eur_data.get("priceChangePercent", 0.0))
    dxy_proxy_change_24h_pct = round(-eur_change_pct, 2)

    # Macro Regime Evaluation
    if dxy_proxy_change_24h_pct > 0.35:
        macro_regime = "STRONG_DOLLAR_HEADWIND"
    elif dxy_proxy_change_24h_pct < -0.35:
        macro_regime = "WEAK_DOLLAR_TAILWIND"
    else:
        macro_regime = "NEUTRAL_MACRO"

    return {
        "btc_dominance_pct": btc_dominance_pct,
        "gold_price": gold_price,
        "gold_change_24h_pct": gold_change_24h_pct,
        "eth_btc_ratio": eth_btc_ratio,
        "eth_btc_change_24h_pct": eth_btc_change_24h_pct,
        "dxy_proxy_change_24h_pct": dxy_proxy_change_24h_pct,
        "macro_regime": macro_regime
    }


def get_recent_news(limit: int = 6) -> List[Dict[str, str]]:
    """
    Fetches and filters BTC-focused headlines from Cointelegraph and CoinDesk.
    Prioritizes stories concerning BTC, ETF, Fed/Macro, Miners, and Whales.
    """
    sources = [
        ("https://cointelegraph.com/rss", "Cointelegraph"),
        ("https://www.coindesk.com/arc/outboundfeeds/rss/", "CoinDesk")
    ]
    news_items = []
    keywords = ["btc", "bitcoin", "etf", "fed", "macro", "miner", "hashrate", "whale", "sec", "inflow", "outflow", "rate"]

    for feed_url, source_name in sources:
        try:
            req = urllib.request.Request(feed_url, headers=HEADERS)
            with urllib.request.urlopen(req, context=_SSL_CTX, timeout=5) as response:
                xml_data = response.read()
                root = ET.fromstring(xml_data)
                for item in root.findall(".//item")[:10]:
                    title = item.find("title").text if item.find("title") is not None else ""
                    link = item.find("link").text if item.find("link") is not None else ""
                    pub_date = item.find("pubDate").text if item.find("pubDate") is not None else ""

                    lower = title.lower()
                    # Check relevance
                    is_btc_relevant = any(k in lower for k in keywords)

                    sentiment = "NEUTRAL"
                    if any(w in lower for w in ["soar", "surge", "ath", "inflow", "rally", "bull", "record", "gain", "accumulat"]):
                        sentiment = "BULLISH"
                    elif any(w in lower for w in ["drop", "dump", "crash", "outflow", "hack", "ban", "loss", "plunge", "reject"]):
                        sentiment = "BEARISH"

                    news_items.append({
                        "title": title.strip(),
                        "link": link.strip(),
                        "published": pub_date.strip()[:25],
                        "source": source_name,
                        "sentiment_hint": sentiment,
                        "priority": 1 if is_btc_relevant else 0
                    })
        except Exception as e:
            logger.warning(f"Failed fetching news from {source_name}: {e}")

    # Sort so priority (BTC/Macro relevant) news comes first
    news_items.sort(key=lambda x: x["priority"], reverse=True)
    return news_items[:limit]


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
    perps = get_binance_perps_data(btc_price)
    ob = get_orderbook_liquidity(btc_price)
    onchain = get_onchain_and_sentiment()
    macro = get_macro_and_cross_asset()
    news = get_recent_news(limit=6)

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "spot": spot,
        "coinbase": cb,
        "perps": perps,
        "orderbook": ob,
        "onchain": onchain,
        "macro": macro,
        "news": news
    }


if __name__ == "__main__":
    print("Testing upgraded market_data.py...")
    d = get_btc_full_market_data()
    print(f"BTC Spot Price: ${d['spot']['price']:,.2f}")
    print(f"24h Taker Buy Ratio: {d['spot']['taker_buy_ratio']*100:.2f}%")
    print(f"Perp OI: ${d['perps']['open_interest_usd']/1e9:.2f}B | 4h: {d['perps']['oi_change_4h_pct']:+.2f}% | 24h: {d['perps']['oi_change_24h_pct']:+.2f}% | Basis: {d['perps']['perp_basis_pct']:+.4f}% | State: {d['perps']['leverage_state']}")
    print(f"Hashrate: {d['onchain']['hashrate_eh']} EH/s (30d MA: {d['onchain']['hashrate_ma30_eh']} vs 60d MA: {d['onchain']['hashrate_ma60_eh']}) -> Hash Ribbon: {d['onchain']['hash_ribbon_state']}")
    print(f"Diff Adj Est: {d['onchain']['difficulty_change_est_pct']:+.2f}% (Blocks: {d['onchain']['difficulty_remaining_blocks']})")
    print(f"Macro: BTC Dominance: {d['macro']['btc_dominance_pct']}% | Gold: ${d['macro']['gold_price']:,.2f} | DXY Proxy: {d['macro']['dxy_proxy_change_24h_pct']:+.2f}% ({d['macro']['macro_regime']})")
    print(f"News: {len(d['news'])} headlines fetched")
