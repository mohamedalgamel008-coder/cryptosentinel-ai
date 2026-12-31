import time
from typing import Any, Dict, List

import httpx

COINGECKO_BASE = "https://api.coingecko.com/api/v3"
PRICE_TTL_SECONDS = 60
CHART_TTL_SECONDS = 300

_PRICE_CACHE: Dict[str, Dict[str, Any]] = {}
_CHART_CACHE: Dict[str, Dict[str, Any]] = {}


def _get_headers() -> Dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": "CryptoSentinel-AI/2.0",
    }


async def fetch_coin_metrics(coin_id: str) -> Dict[str, Any]:
    """Fetch live price, 24h change, and 24h volume with 60s TTL cache."""
    coin_id = coin_id.strip().lower()
    now = time.time()

    cached = _PRICE_CACHE.get(coin_id)
    if cached and (now - cached["ts"]) < PRICE_TTL_SECONDS:
        return {**cached["data"], "cached": True}

    url = f"{COINGECKO_BASE}/simple/price"
    params = {
        "ids": coin_id,
        "vs_currencies": "usd",
        "include_24hr_change": "true",
        "include_24hr_vol": "true",
    }

    async with httpx.AsyncClient(timeout=12.0, headers=_get_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code == 429:
            if cached:
                return {**cached["data"], "cached": True}
            raise RuntimeError("CoinGecko rate limit reached. Please retry in a minute.")
        resp.raise_for_status()
        payload = resp.json()

    if coin_id not in payload:
        raise ValueError(f"Coin '{coin_id}' not found on CoinGecko.")

    item = payload[coin_id]
    data = {
        "coin": coin_id,
        "price_usd": float(item.get("usd", 0.0) or 0.0),
        "change_24h_pct": float(item.get("usd_24h_change", 0.0) or 0.0),
        "volume_24h_usd": float(item.get("usd_24h_vol", 0.0) or 0.0),
    }
    _PRICE_CACHE[coin_id] = {"ts": now, "data": data}
    return {**data, "cached": False}


async def fetch_coin_chart(coin_id: str, days: int = 7) -> Dict[str, Any]:
    """Fetch 7-day price history with 5-min TTL cache and basic S/R metrics."""
    coin_id = coin_id.strip().lower()
    cache_key = f"{coin_id}:{days}"
    now = time.time()

    cached = _CHART_CACHE.get(cache_key)
    if cached and (now - cached["ts"]) < CHART_TTL_SECONDS:
        return {**cached["data"], "cached": True}

    url = f"{COINGECKO_BASE}/coins/{coin_id}/market_chart"
    params = {"vs_currency": "usd", "days": str(days)}

    async with httpx.AsyncClient(timeout=15.0, headers=_get_headers()) as client:
        resp = await client.get(url, params=params)
        if resp.status_code == 429:
            if cached:
                return {**cached["data"], "cached": True}
            raise RuntimeError("CoinGecko chart rate limit reached. Please retry shortly.")
        resp.raise_for_status()
        payload = resp.json()

    raw_prices: List[List[float]] = payload.get("prices", [])
    if not raw_prices:
        raise ValueError(f"No historical chart data found for '{coin_id}'.")

    # Downsample to ~56 points for crisp, fast chart rendering.
    step = max(1, len(raw_prices) // 56)
    sampled = raw_prices[::step]
    if sampled[-1] != raw_prices[-1]:
        sampled.append(raw_prices[-1])

    all_values = [float(p[1]) for p in raw_prices]
    first_price = all_values[0]
    last_price = all_values[-1]
    change_7d_pct = ((last_price - first_price) / first_price * 100.0) if first_price else 0.0

    data = {
        "coin": coin_id,
        "days": days,
        "points": [
            {"ts": int(ts_ms), "price": round(float(val), 6 if float(val) < 1 else 2)}
            for ts_ms, val in sampled
        ],
        "support_7d": round(min(all_values), 6 if min(all_values) < 1 else 2),
        "resistance_7d": round(max(all_values), 6 if max(all_values) < 1 else 2),
        "avg_7d": round(sum(all_values) / len(all_values), 6 if last_price < 1 else 2),
        "change_7d_pct": round(change_7d_pct, 2),
    }
    _CHART_CACHE[cache_key] = {"ts": now, "data": data}
    return {**data, "cached": False}
