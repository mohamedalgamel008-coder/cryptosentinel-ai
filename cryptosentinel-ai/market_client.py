import time
from typing import Any, Dict, List, Optional

import httpx

YAHOO_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
COINBASE_BASE = "https://api.exchange.coinbase.com"
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

PRICE_TTL_SECONDS = 12
CHART_TTL_SECONDS = 60

_PRICE_CACHE: Dict[str, Dict[str, Any]] = {}
_CHART_CACHE: Dict[str, Dict[str, Any]] = {}

# Unified Market Catalog: Crypto, Stocks, Forex & Metals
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

ASSET_INDEX: Dict[str, Dict[str, str]] = {}
for _mkt, _items in MARKETS.items():
    for _item in _items:
        ASSET_INDEX[_item["id"]] = {**_item, "market": _mkt}

# Timeframe config for Yahoo Finance v8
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
        "Accept": "application/json,text/plain,*/*",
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
    params = {"interval": interval, "range": range_str}
    async with httpx.AsyncClient(timeout=10.0, headers=_browser_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return None
        payload = resp.json()
    results = (payload.get("chart") or {}).get("result") or []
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
    vol_base = float(d.get("volume", 0) or 0)
    if last <= 0:
        return None
    change_pct = ((last - open_p) / open_p * 100.0) if open_p else 0.0
    return {
        "coin": asset_id,
        "price_usd": last,
        "change_24h_pct": change_pct,
        "volume_24h_usd": vol_base * last,
        "provider": "coinbase",
    }


async def _fetch_price_coingecko(asset_id: str) -> Optional[Dict[str, Any]]:
    url = f"{COINGECKO_BASE}/simple/price"
    params = {
        "ids": asset_id,
        "vs_currencies": "usd",
        "include_24hr_change": "true",
        "include_24hr_vol": "true",
    }
    async with httpx.AsyncClient(timeout=8.0, headers=_browser_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return None
        payload = resp.json()
    if asset_id not in payload:
        return None
    item = payload[asset_id]
    return {
        "coin": asset_id,
        "price_usd": float(item.get("usd", 0) or 0),
        "change_24h_pct": float(item.get("usd_24h_change", 0) or 0),
        "volume_24h_usd": float(item.get("usd_24h_vol", 0) or 0),
        "provider": "coingecko",
    }


async def fetch_coin_metrics(asset_id: str) -> Dict[str, Any]:
    """Unified zero-key live pricing: Yahoo Finance primary (works on US Vercel IPs!) -> Coinbase -> CoinGecko."""
    info = get_asset_info(asset_id)
    key = info["id"]
    now = time.time()

    cached = _PRICE_CACHE.get(key)
    if cached and (now - cached["ts"]) < PRICE_TTL_SECONDS:
        return {**cached["data"], "cached": True, "market": info["market"], "label": info["label"]}

    data: Optional[Dict[str, Any]] = None

    # 1. Primary: Yahoo Finance v8 (supports Crypto, Stocks, Forex, Gold — zero geo-block!)
    try:
        res = await _fetch_yahoo_chart_raw(info["yahoo"], "1d", "5d")
        if res:
            meta = res.get("meta") or {}
            price = float(meta.get("regularMarketPrice") or 0)
            prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price)
            vol = float(meta.get("regularMarketVolume") or 0)
            if price > 0:
                # For Yahoo crypto, regularMarketVolume is quote volume in USD already; for stocks multiply by price
                vol_usd = vol if info["market"] == "crypto" else (vol * price if info["market"] == "stocks" else vol)
                chg = ((price - prev) / prev * 100.0) if prev else 0.0
                # Use last 2 closes when available for accurate 24h delta
                closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
                valid_closes = [float(c) for c in closes if c is not None]
                if len(valid_closes) >= 2 and valid_closes[-2] > 0:
                    chg = (price - valid_closes[-2]) / valid_closes[-2] * 100.0
                data = {
                    "coin": key,
                    "price_usd": price,
                    "change_24h_pct": chg,
                    "volume_24h_usd": vol_usd,
                    "provider": "yahoo",
                }
    except Exception:
        data = None

    # 2. Backup for Crypto: Coinbase Exchange (works globally including US IPs)
    if data is None and info.get("coinbase"):
        try:
            data = await _fetch_price_coinbase(info["coinbase"], key)
        except Exception:
            data = None

    # 3. Last resort for Crypto: CoinGecko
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
    """Unified multi-timeframe chart data (1m, 2m, 1h, 1d, 1w, 1y, max) via Yahoo Finance primary."""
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

    # 1. Primary: Yahoo Finance v8
    try:
        res = await _fetch_yahoo_chart_raw(info["yahoo"], cfg["interval"], cfg["range"])
        if res:
            timestamps = res.get("timestamp") or []
            closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            raw_pts = [
                (int(ts) * 1000, float(cl))
                for ts, cl in zip(timestamps, closes)
                if ts is not None and cl is not None and float(cl) > 0
            ]
            if len(raw_pts) >= 2:
                # Keep chart snappy (~120 points max)
                step = max(1, len(raw_pts) // 120)
                sampled = raw_pts[::step]
                if sampled[-1] != raw_pts[-1]:
                    sampled.append(raw_pts[-1])

                values = [p[1] for p in raw_pts]
                ref = values[-1]
                chg = ((ref - values[0]) / values[0] * 100.0) if values[0] else 0.0
                sup = _round_price(min(values), ref)
                res_lvl = _round_price(max(values), ref)
                avg = _round_price(sum(values) / len(values), ref)

                data = {
                    "coin": key,
                    "market": info["market"],
                    "timeframe": tf,
                    "provider": "yahoo",
                    "points": [{"ts": ts, "price": _round_price(val, ref)} for ts, val in sampled],
                    "support": sup,
                    "resistance": res_lvl,
                    "avg_price": avg,
                    "change_pct": round(chg, 2),
                }
    except Exception:
        data = None

    # 2. Backup for Crypto: CoinGecko
    if data is None and info["market"] == "crypto":
        try:
            url = f"{COINGECKO_BASE}/coins/{key}/market_chart"
            async with httpx.AsyncClient(timeout=10.0, headers=_browser_headers()) as client:
                resp = await client.get(url, params={"vs_currency": "usd", "days": cfg["cg_days"]})
                if resp.status_code == 200:
                    raw_prices = (resp.json() or {}).get("prices") or []
                    if len(raw_prices) >= 2:
                        step = max(1, len(raw_prices) // 100)
                        sampled = raw_prices[::step]
                        values = [float(p[1]) for p in raw_prices]
                        ref = values[-1]
                        chg = ((ref - values[0]) / values[0] * 100.0) if values[0] else 0.0
                        data = {
                            "coin": key,
                            "market": info["market"],
                            "timeframe": tf,
                            "provider": "coingecko",
                            "points": [{"ts": int(ts), "price": _round_price(float(val), ref)} for ts, val in sampled],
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
