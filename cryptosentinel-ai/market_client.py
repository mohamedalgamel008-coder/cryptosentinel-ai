import time
from typing import Any, Dict, List, Optional

import httpx

COINGECKO_BASE = "https://api.coingecko.com/api/v3"
BINANCE_BASE = "https://api.binance.com/api/v3"

PRICE_TTL_SECONDS = 90
CHART_TTL_SECONDS = 180

_PRICE_CACHE: Dict[str, Dict[str, Any]] = {}
_CHART_CACHE: Dict[str, Dict[str, Any]] = {}

# Map CoinGecko IDs -> Binance USDT trading pairs
BINANCE_SYMBOLS: Dict[str, str] = {
    "bitcoin": "BTCUSDT",
    "ethereum": "ETHUSDT",
    "solana": "SOLUSDT",
    "binancecoin": "BNBUSDT",
    "ripple": "XRPUSDT",
    "cardano": "ADAUSDT",
    "dogecoin": "DOGEUSDT",
    "the-open-network": "TONUSDT",
    "tron": "TRXUSDT",
    "chainlink": "LINKUSDT",
    "avalanche-2": "AVAXUSDT",
    "polkadot": "DOTUSDT",
    "litecoin": "LTCUSDT",
    "sui": "SUIUSDT",
    "near": "NEARUSDT",
    "aptos": "APTUSDT",
    "arbitrum": "ARBUSDT",
    "optimism": "OPUSDT",
    "uniswap": "UNIUSDT",
    "pepe": "PEPEUSDT",
}

# Supported timeframes -> (binance_interval, limit, aggregate_group, coingecko_days)
TIMEFRAME_MAP: Dict[str, Dict[str, Any]] = {
    "1m": {"interval": "1m", "limit": 90, "group": 1, "cg_days": "1"},
    "2m": {"interval": "1m", "limit": 180, "group": 2, "cg_days": "1"},
    "1h": {"interval": "1h", "limit": 96, "group": 1, "cg_days": "4"},
    "1d": {"interval": "1d", "limit": 60, "group": 1, "cg_days": "60"},
    "1w": {"interval": "1w", "limit": 52, "group": 1, "cg_days": "365"},
    "1y": {"interval": "1d", "limit": 365, "group": 1, "cg_days": "365"},
    "max": {"interval": "1w", "limit": 1000, "group": 1, "cg_days": "max"},
}


def _headers() -> Dict[str, str]:
    return {"Accept": "application/json", "User-Agent": "CryptoSentinel-AI/3.0"}


def _round_price(value: float, ref: Optional[float] = None) -> float:
    target = ref if ref is not None else value
    if target < 0.0001:
        return round(float(value), 8)
    if target < 0.01:
        return round(float(value), 6)
    if target < 1:
        return round(float(value), 4)
    return round(float(value), 2)


async def _fetch_price_binance(coin_id: str) -> Optional[Dict[str, Any]]:
    symbol = BINANCE_SYMBOLS.get(coin_id)
    if not symbol:
        return None
    url = f"{BINANCE_BASE}/ticker/24hr"
    async with httpx.AsyncClient(timeout=8.0, headers=_headers()) as client:
        resp = await client.get(url, params={"symbol": symbol})
        if resp.status_code != 200:
            return None
        d = resp.json()
    return {
        "coin": coin_id,
        "price_usd": float(d.get("lastPrice", 0.0) or 0.0),
        "change_24h_pct": float(d.get("priceChangePercent", 0.0) or 0.0),
        "volume_24h_usd": float(d.get("quoteVolume", 0.0) or 0.0),
        "provider": "binance",
    }


async def _fetch_price_coingecko(coin_id: str) -> Dict[str, Any]:
    url = f"{COINGECKO_BASE}/simple/price"
    params = {
        "ids": coin_id,
        "vs_currencies": "usd",
        "include_24hr_change": "true",
        "include_24hr_vol": "true",
    }
    async with httpx.AsyncClient(timeout=10.0, headers=_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code == 429:
            raise RuntimeError("Rate limit reached on backup provider. Please retry shortly.")
        resp.raise_for_status()
        payload = resp.json()
    if coin_id not in payload:
        raise ValueError(f"Coin '{coin_id}' not found.")
    item = payload[coin_id]
    return {
        "coin": coin_id,
        "price_usd": float(item.get("usd", 0.0) or 0.0),
        "change_24h_pct": float(item.get("usd_24h_change", 0.0) or 0.0),
        "volume_24h_usd": float(item.get("usd_24h_vol", 0.0) or 0.0),
        "provider": "coingecko",
    }


async def fetch_coin_metrics(coin_id: str) -> Dict[str, Any]:
    """Fetch live price using Binance (primary, no rate-limit headaches) with CoinGecko fallback."""
    coin_id = coin_id.strip().lower()
    now = time.time()

    cached = _PRICE_CACHE.get(coin_id)
    if cached and (now - cached["ts"]) < PRICE_TTL_SECONDS:
        return {**cached["data"], "cached": True}

    data: Optional[Dict[str, Any]] = None
    try:
        data = await _fetch_price_binance(coin_id)
    except Exception:
        data = None

    if data is None:
        try:
            data = await _fetch_price_coingecko(coin_id)
        except Exception:
            if cached:
                return {**cached["data"], "cached": True}
            raise

    _PRICE_CACHE[coin_id] = {"ts": now, "data": data}
    return {**data, "cached": False}


async def _fetch_chart_binance(coin_id: str, tf: str) -> Optional[Dict[str, Any]]:
    symbol = BINANCE_SYMBOLS.get(coin_id)
    if not symbol:
        return None
    cfg = TIMEFRAME_MAP[tf]
    url = f"{BINANCE_BASE}/klines"
    params = {"symbol": symbol, "interval": cfg["interval"], "limit": cfg["limit"]}

    async with httpx.AsyncClient(timeout=10.0, headers=_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return None
        klines = resp.json()

    if not klines or not isinstance(klines, list):
        return None

    group = cfg["group"]
    if group > 1:
        merged = []
        for i in range(0, len(klines), group):
            chunk = klines[i : i + group]
            if chunk:
                merged.append(chunk[-1])
        klines = merged

    points: List[Dict[str, Any]] = []
    values: List[float] = []
    for k in klines:
        ts_ms = int(k[0])
        close_price = float(k[4])
        values.append(close_price)
        points.append({"ts": ts_ms, "price": _round_price(close_price)})

    ref = values[-1]
    first_price = values[0]
    change_pct = ((ref - first_price) / first_price * 100.0) if first_price else 0.0

    return {
        "coin": coin_id,
        "timeframe": tf,
        "provider": "binance",
        "points": points,
        "support": _round_price(min(values), ref),
        "resistance": _round_price(max(values), ref),
        "avg_price": _round_price(sum(values) / len(values), ref),
        "change_pct": round(change_pct, 2),
        # Compatibility aliases for existing AI analyzer calls
        "support_7d": _round_price(min(values), ref),
        "resistance_7d": _round_price(max(values), ref),
        "avg_7d": _round_price(sum(values) / len(values), ref),
        "change_7d_pct": round(change_pct, 2),
    }


async def _fetch_chart_coingecko(coin_id: str, tf: str) -> Dict[str, Any]:
    cfg = TIMEFRAME_MAP[tf]
    url = f"{COINGECKO_BASE}/coins/{coin_id}/market_chart"
    params = {"vs_currency": "usd", "days": cfg["cg_days"]}

    async with httpx.AsyncClient(timeout=12.0, headers=_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code == 429:
            raise RuntimeError("Chart provider busy. Please retry in a moment.")
        resp.raise_for_status()
        payload = resp.json()

    raw_prices = payload.get("prices", [])
    if not raw_prices:
        raise ValueError(f"No historical chart data found for '{coin_id}'.")

    step = max(1, len(raw_prices) // 90)
    sampled = raw_prices[::step]
    if sampled[-1] != raw_prices[-1]:
        sampled.append(raw_prices[-1])

    all_values = [float(p[1]) for p in raw_prices]
    ref = all_values[-1]
    first_price = all_values[0]
    change_pct = ((ref - first_price) / first_price * 100.0) if first_price else 0.0

    return {
        "coin": coin_id,
        "timeframe": tf,
        "provider": "coingecko",
        "points": [{"ts": int(ts), "price": _round_price(float(val), ref)} for ts, val in sampled],
        "support": _round_price(min(all_values), ref),
        "resistance": _round_price(max(all_values), ref),
        "avg_price": _round_price(sum(all_values) / len(all_values), ref),
        "change_pct": round(change_pct, 2),
        "support_7d": _round_price(min(all_values), ref),
        "resistance_7d": _round_price(max(all_values), ref),
        "avg_7d": _round_price(sum(all_values) / len(all_values), ref),
        "change_7d_pct": round(change_pct, 2),
    }


async def fetch_coin_chart(coin_id: str, timeframe: str = "1d") -> Dict[str, Any]:
    """Fetch chart series for 1m/2m/1h/1d/1w/1y/max with TTL cache and Binance primary."""
    coin_id = coin_id.strip().lower()
    tf = timeframe.strip().lower()
    if tf not in TIMEFRAME_MAP:
        tf = "1d"

    cache_key = f"{coin_id}:{tf}"
    now = time.time()
    cached = _CHART_CACHE.get(cache_key)
    ttl = 30 if tf in ("1m", "2m") else CHART_TTL_SECONDS
    if cached and (now - cached["ts"]) < ttl:
        return {**cached["data"], "cached": True}

    data: Optional[Dict[str, Any]] = None
    try:
        data = await _fetch_chart_binance(coin_id, tf)
    except Exception:
        data = None

    if data is None:
        try:
            data = await _fetch_chart_coingecko(coin_id, tf)
        except Exception:
            if cached:
                return {**cached["data"], "cached": True}
            raise

    _CHART_CACHE[cache_key] = {"ts": now, "data": data}
    return {**data, "cached": False}
