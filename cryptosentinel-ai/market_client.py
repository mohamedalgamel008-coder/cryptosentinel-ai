import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

import httpx

YAHOO_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline"
COINBASE_BASE = "https://api.exchange.coinbase.com"
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

PRICE_TTL_SECONDS = 12
CHART_TTL_SECONDS = 60
NEWS_TTL_SECONDS = 600

_PRICE_CACHE: Dict[str, Dict[str, Any]] = {}
_CHART_CACHE: Dict[str, Dict[str, Any]] = {}
_NEWS_CACHE: Dict[str, Dict[str, Any]] = {}

MARKETS: Dict[str, List[Dict[str, str]]] = {
    "crypto": [
        {"id": "bitcoin", "label": "Bitcoin (BTC)", "short": "BTC", "yahoo": "BTC-USD", "coinbase": "BTC-USD"},
        {"id": "ethereum", "label": "Ethereum (ETH)", "short": "ETH", "yahoo": "ETH-USD", "coinbase": "ETH-USD"},
        {"id": "solana", "label": "Solana (SOL)", "short": "SOL", "yahoo": "SOL-USD", "coinbase": "SOL-USD"},
        {"id": "ripple", "label": "XRP (XRP)", "short": "XRP", "yahoo": "XRP-USD", "coinbase": "XRP-USD"},
        {"id": "binancecoin", "label": "BNB (BNB)", "short": "BNB", "yahoo": "BNB-USD", "coinbase": ""},
        {"id": "cardano", "label": "Cardano (ADA)", "short": "ADA", "yahoo": "ADA-USD", "coinbase": "ADA-USD"},
        {"id": "dogecoin", "label": "Dogecoin (DOGE)", "short": "DOGE", "yahoo": "DOGE-USD", "coinbase": "DOGE-USD"},
        {"id": "chainlink", "label": "Chainlink (LINK)", "short": "LINK", "yahoo": "LINK-USD", "coinbase": "LINK-USD"},
        {"id": "avalanche-2", "label": "Avalanche (AVAX)", "short": "AVAX", "yahoo": "AVAX-USD", "coinbase": "AVAX-USD"},
        {"id": "the-open-network", "label": "Toncoin (TON)", "short": "TON", "yahoo": "TON11419-USD", "coinbase": ""},
        {"id": "litecoin", "label": "Litecoin (LTC)", "short": "LTC", "yahoo": "LTC-USD", "coinbase": "LTC-USD"},
        {"id": "polkadot", "label": "Polkadot (DOT)", "short": "DOT", "yahoo": "DOT-USD", "coinbase": "DOT-USD"},
        {"id": "sui", "label": "Sui (SUI)", "short": "SUI", "yahoo": "SUI20947-USD", "coinbase": "SUI-USD"},
        {"id": "near", "label": "NEAR Protocol (NEAR)", "short": "NEAR", "yahoo": "NEAR-USD", "coinbase": "NEAR-USD"},
        {"id": "tron", "label": "TRON (TRX)", "short": "TRX", "yahoo": "TRX-USD", "coinbase": ""},
    ],
    "stocks": [
        {"id": "nvda", "label": "NVIDIA (NVDA)", "short": "NVDA", "yahoo": "NVDA", "coinbase": ""},
        {"id": "aapl", "label": "Apple (AAPL)", "short": "AAPL", "yahoo": "AAPL", "coinbase": ""},
        {"id": "msft", "label": "Microsoft (MSFT)", "short": "MSFT", "yahoo": "MSFT", "coinbase": ""},
        {"id": "tsla", "label": "Tesla (TSLA)", "short": "TSLA", "yahoo": "TSLA", "coinbase": ""},
        {"id": "amzn", "label": "Amazon (AMZN)", "short": "AMZN", "yahoo": "AMZN", "coinbase": ""},
        {"id": "googl", "label": "Alphabet / Google (GOOGL)", "short": "GOOGL", "yahoo": "GOOGL", "coinbase": ""},
        {"id": "meta", "label": "Meta Platforms (META)", "short": "META", "yahoo": "META", "coinbase": ""},
        {"id": "amd", "label": "AMD (AMD)", "short": "AMD", "yahoo": "AMD", "coinbase": ""},
        {"id": "spy", "label": "S&P 500 ETF (SPY)", "short": "SPY", "yahoo": "SPY", "coinbase": ""},
        {"id": "qqq", "label": "Nasdaq 100 ETF (QQQ)", "short": "QQQ", "yahoo": "QQQ", "coinbase": ""},
    ],
    "forex": [
        {"id": "eurusd", "label": "EUR / USD", "short": "EUR/USD", "yahoo": "EURUSD=X", "coinbase": ""},
        {"id": "gbpusd", "label": "GBP / USD", "short": "GBP/USD", "yahoo": "GBPUSD=X", "coinbase": ""},
        {"id": "usdjpy", "label": "USD / JPY", "short": "USD/JPY", "yahoo": "JPY=X", "coinbase": ""},
        {"id": "usdegp", "label": "USD / EGP", "short": "USD/EGP", "yahoo": "EGP=X", "coinbase": ""},
        {"id": "gold", "label": "Gold Spot (XAU/USD)", "short": "GOLD", "yahoo": "GC=F", "coinbase": ""},
        {"id": "silver", "label": "Silver (XAG/USD)", "short": "SILVER", "yahoo": "SI=F", "coinbase": ""},
        {"id": "oil", "label": "Crude Oil (WTI)", "short": "WTI", "yahoo": "CL=F", "coinbase": ""},
        {"id": "dxy", "label": "US Dollar Index (DXY)", "short": "DXY", "yahoo": "DX-Y.NYB", "coinbase": ""},
    ],
}

MARKET_NEWS_SYMBOLS: Dict[str, str] = {
    "crypto": "BTC-USD,ETH-USD,SOL-USD",
    "stocks": "NVDA,AAPL,MSFT,SPY",
    "forex": "EURUSD=X,GC=F,DX-Y.NYB",
}

ASSET_INDEX: Dict[str, Dict[str, str]] = {}
for _mkt, _items in MARKETS.items():
    for _item in _items:
        ASSET_INDEX[_item["id"]] = {**_item, "market": _mkt}

TIMEFRAME_MAP: Dict[str, Dict[str, str]] = {
    "1m": {"interval": "1m", "range": "1d", "cg_days": "1"},
    "2m": {"interval": "2m", "range": "1d", "cg_days": "1"},
    "1h": {"interval": "60m", "range": "5d", "cg_days": "5"},
    "1d": {"interval": "1d", "range": "3mo", "cg_days": "60"},
    "1w": {"interval": "1wk", "range": "1y", "cg_days": "365"},
    "1y": {"interval": "1d", "range": "1y", "cg_days": "365"},
    "max": {"interval": "1wk", "range": "5y", "cg_days": "max"},
}


def _browser_headers() -> Dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json,text/xml,application/xml,text/plain,*/*",
    }


def _round_price(value: float, ref: Optional[float] = None) -> float:
    target = ref if ref is not None else value
    if target < 0.0001:
        return round(float(value), 8)
    if target < 0.01:
        return round(float(value), 6)
    if target < 10:
        return round(float(value), 4)
    return round(float(value), 2)


def get_asset_info(asset_id: str) -> Dict[str, str]:
    key = asset_id.strip().lower()
    if key in ASSET_INDEX:
        return ASSET_INDEX[key]
    return {"id": key, "label": key.upper(), "short": key.upper(), "yahoo": f"{key.upper()}-USD", "coinbase": "", "market": "crypto"}


async def _fetch_yahoo_chart_raw(yahoo_symbol: str, interval: str, range_str: str) -> Optional[Dict[str, Any]]:
    url = f"{YAHOO_BASE}/{yahoo_symbol}"
    async with httpx.AsyncClient(timeout=10.0, headers=_browser_headers()) as client:
        resp = await client.get(url, params={"interval": interval, "range": range_str})
        if resp.status_code != 200:
            return None
        results = ((resp.json() or {}).get("chart") or {}).get("result") or []
    return results[0] if results else None


async def _fetch_price_coinbase(product_id: str, asset_id: str) -> Optional[Dict[str, Any]]:
    if not product_id:
        return None
    url = f"{COINBASE_BASE}/products/{product_id}/stats"
    async with httpx.AsyncClient(timeout=8.0, headers=_browser_headers()) as client:
        resp = await client.get(url)
        if resp.status_code != 200:
            return None
        d = resp.json()
    last = float(d.get("last", 0) or 0)
    open_p = float(d.get("open", last) or last)
    high_p = float(d.get("high", last) or last)
    low_p = float(d.get("low", last) or last)
    vol_base = float(d.get("volume", 0) or 0)
    if last <= 0:
        return None
    return {
        "coin": asset_id,
        "price_usd": last,
        "change_24h_pct": ((last - open_p) / open_p * 100.0) if open_p else 0.0,
        "volume_24h_usd": vol_base * last,
        "day_high": high_p,
        "day_low": low_p,
        "provider": "coinbase",
    }


async def _fetch_price_coingecko(asset_id: str) -> Optional[Dict[str, Any]]:
    url = f"{COINGECKO_BASE}/simple/price"
    params = {"ids": asset_id, "vs_currencies": "usd", "include_24hr_change": "true", "include_24hr_vol": "true"}
    async with httpx.AsyncClient(timeout=8.0, headers=_browser_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return None
        payload = resp.json()
    if asset_id not in payload:
        return None
    item = payload[asset_id]
    p = float(item.get("usd", 0) or 0)
    return {
        "coin": asset_id,
        "price_usd": p,
        "change_24h_pct": float(item.get("usd_24h_change", 0) or 0),
        "volume_24h_usd": float(item.get("usd_24h_vol", 0) or 0),
        "day_high": p,
        "day_low": p,
        "provider": "coingecko",
    }


async def fetch_coin_metrics(asset_id: str) -> Dict[str, Any]:
    info = get_asset_info(asset_id)
    key = info["id"]
    now = time.time()

    cached = _PRICE_CACHE.get(key)
    if cached and (now - cached["ts"]) < PRICE_TTL_SECONDS:
        return {**cached["data"], "cached": True, "market": info["market"], "label": info["label"]}

    data: Optional[Dict[str, Any]] = None
    try:
        res = await _fetch_yahoo_chart_raw(info["yahoo"], "1d", "5d")
        if res:
            meta = res.get("meta") or {}
            price = float(meta.get("regularMarketPrice") or 0)
            prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price)
            vol = float(meta.get("regularMarketVolume") or 0)
            day_high = float(meta.get("regularMarketDayHigh") or price)
            day_low = float(meta.get("regularMarketDayLow") or price)
            if price > 0:
                vol_usd = vol if info["market"] == "crypto" else (vol * price if info["market"] == "stocks" else vol)
                chg = ((price - prev) / prev * 100.0) if prev else 0.0
                closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
                valid_closes = [float(c) for c in closes if c is not None]
                if len(valid_closes) >= 2 and valid_closes[-2] > 0:
                    chg = (price - valid_closes[-2]) / valid_closes[-2] * 100.0
                data = {
                    "coin": key,
                    "price_usd": price,
                    "change_24h_pct": chg,
                    "volume_24h_usd": vol_usd,
                    "day_high": _round_price(day_high, price),
                    "day_low": _round_price(day_low, price),
                    "provider": "yahoo",
                }
    except Exception:
        data = None

    if data is None and info.get("coinbase"):
        try:
            data = await _fetch_price_coinbase(info["coinbase"], key)
        except Exception:
            data = None

    if data is None and info["market"] == "crypto":
        try:
            data = await _fetch_price_coingecko(key)
        except Exception:
            data = None

    if data is None:
        if cached:
            return {**cached["data"], "cached": True, "market": info["market"], "label": info["label"]}
        raise RuntimeError(f"Live data temporarily unavailable for {info['label']}.")

    _PRICE_CACHE[key] = {"ts": now, "data": data}
    return {**data, "cached": False, "market": info["market"], "label": info["label"]}


async def fetch_coin_chart(asset_id: str, timeframe: str = "1d") -> Dict[str, Any]:
    """Return full OHLC candlestick series + close prices for Line/Area/Candles/Heikin-Ashi."""
    info = get_asset_info(asset_id)
    key = info["id"]
    tf = timeframe.strip().lower()
    if tf not in TIMEFRAME_MAP:
        tf = "1d"

    cache_key = f"{key}:{tf}"
    now = time.time()
    cached = _CHART_CACHE.get(cache_key)
    ttl = 20 if tf in ("1m", "2m") else CHART_TTL_SECONDS
    if cached and (now - cached["ts"]) < ttl:
        return {**cached["data"], "cached": True}

    cfg = TIMEFRAME_MAP[tf]
    data: Optional[Dict[str, Any]] = None

    try:
        res = await _fetch_yahoo_chart_raw(info["yahoo"], cfg["interval"], cfg["range"])
        if res:
            timestamps = res.get("timestamp") or []
            q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
            opens = q.get("open") or []
            highs = q.get("high") or []
            lows = q.get("low") or []
            closes = q.get("close") or []

            raw_pts = []
            for ts, o, h, l, c in zip(timestamps, opens, highs, lows, closes):
                if None in (ts, c) or float(c) <= 0:
                    continue
                cf = float(c)
                of = float(o) if o is not None and float(o) > 0 else cf
                hf = float(h) if h is not None and float(h) > 0 else max(of, cf)
                lf = float(l) if l is not None and float(l) > 0 else min(of, cf)
                raw_pts.append((int(ts) * 1000, of, hf, lf, cf))

            if len(raw_pts) >= 2:
                # Aggregate into ~85 candles max so candlesticks stay crisp and readable
                step = max(1, len(raw_pts) // 85)
                sampled = []
                for i in range(0, len(raw_pts), step):
                    chunk = raw_pts[i : i + step]
                    sampled.append(
                        (
                            chunk[-1][0],
                            chunk[0][1],
                            max(x[2] for x in chunk),
                            min(x[3] for x in chunk),
                            chunk[-1][4],
                        )
                    )

                values = [p[4] for p in raw_pts]
                all_highs = [p[2] for p in raw_pts]
                all_lows = [p[3] for p in raw_pts]
                ref = values[-1]
                chg = ((ref - values[0]) / values[0] * 100.0) if values[0] else 0.0

                data = {
                    "coin": key,
                    "market": info["market"],
                    "timeframe": tf,
                    "provider": "yahoo",
                    "points": [
                        {
                            "ts": ts,
                            "open": _round_price(o, ref),
                            "high": _round_price(h, ref),
                            "low": _round_price(l, ref),
                            "close": _round_price(c, ref),
                            "price": _round_price(c, ref),
                        }
                        for ts, o, h, l, c in sampled
                    ],
                    "support": _round_price(min(all_lows), ref),
                    "resistance": _round_price(max(all_highs), ref),
                    "avg_price": _round_price(sum(values) / len(values), ref),
                    "change_pct": round(chg, 2),
                }
    except Exception:
        data = None

    if data is None and info["market"] == "crypto":
        try:
            url = f"{COINGECKO_BASE}/coins/{key}/market_chart"
            async with httpx.AsyncClient(timeout=10.0, headers=_browser_headers()) as client:
                resp = await client.get(url, params={"vs_currency": "usd", "days": cfg["cg_days"]})
                if resp.status_code == 200:
                    raw_prices = (resp.json() or {}).get("prices") or []
                    if len(raw_prices) >= 2:
                        step = max(1, len(raw_prices) // 80)
                        sampled = raw_prices[::step]
                        values = [float(p[1]) for p in raw_prices]
                        ref = values[-1]
                        chg = ((ref - values[0]) / values[0] * 100.0) if values[0] else 0.0
                        pts = []
                        prev_c = float(sampled[0][1])
                        for ts, val in sampled:
                            cf = float(val)
                            pts.append(
                                {
                                    "ts": int(ts),
                                    "open": _round_price(prev_c, ref),
                                    "high": _round_price(max(prev_c, cf), ref),
                                    "low": _round_price(min(prev_c, cf), ref),
                                    "close": _round_price(cf, ref),
                                    "price": _round_price(cf, ref),
                                }
                            )
                            prev_c = cf
                        data = {
                            "coin": key,
                            "market": info["market"],
                            "timeframe": tf,
                            "provider": "coingecko",
                            "points": pts,
                            "support": _round_price(min(values), ref),
                            "resistance": _round_price(max(values), ref),
                            "avg_price": _round_price(sum(values) / len(values), ref),
                            "change_pct": round(chg, 2),
                        }
        except Exception:
            data = None

    if data is None:
        if cached:
            return {**cached["data"], "cached": True}
        raise RuntimeError(f"Chart data temporarily unavailable for {info['label']}.")

    _CHART_CACHE[cache_key] = {"ts": now, "data": data}
    return {**data, "cached": False}


async def fetch_market_news(market: str = "crypto") -> List[Dict[str, str]]:
    """Fetch trusted live market headlines with source & original link via Yahoo Finance RSS."""
    mkt = market.strip().lower()
    if mkt not in MARKET_NEWS_SYMBOLS:
        mkt = "crypto"

    now = time.time()
    cached = _NEWS_CACHE.get(mkt)
    if cached and (now - cached["ts"]) < NEWS_TTL_SECONDS:
        return cached["items"]

    symbols = MARKET_NEWS_SYMBOLS[mkt]
    items: List[Dict[str, str]] = []
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=_browser_headers()) as client:
            resp = await client.get(YAHOO_RSS, params={"s": symbols, "region": "US", "lang": "en-US"})
            if resp.status_code == 200 and resp.text.strip():
                root = ET.fromstring(resp.text)
                for node in root.findall("./channel/item")[:10]:
                    title = (node.findtext("title") or "").strip()
                    link = (node.findtext("link") or "").strip()
                    pub = (node.findtext("pubDate") or "").strip()
                    source_el = node.find("source")
                    source = (source_el.text.strip() if source_el is not None and source_el.text else "Yahoo Finance")
                    if title and link.startswith("http"):
                        items.append(
                            {
                                "title": title,
                                "link": link,
                                "source": source,
                                "pub_date": pub[:16],
                            }
                        )
    except Exception:
        items = []

    if items:
        _NEWS_CACHE[mkt] = {"ts": now, "items": items}
    elif cached:
        return cached["items"]
    return items
