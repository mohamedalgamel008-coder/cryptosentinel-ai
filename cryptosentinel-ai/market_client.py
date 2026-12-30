import time
import httpx

COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
CACHE_TTL_SECONDS = 60

# كاش بسيط في الذاكرة: { coin: (timestamp, data_dict) }
_CACHE: dict[str, tuple[float, dict]] = {}


def fetch_live_coin(coin: str = "bitcoin") -> dict:
    coin = coin.strip().lower()
    now = time.time()

    # 1) لو موجود في الكاش ولسه جديد، رجّعه فورًا
    if coin in _CACHE:
        ts, cached_data = _CACHE[coin]
        if now - ts < CACHE_TTL_SECONDS:
            return {**cached_data, "cached": True}

    # 2) اسحب السعر اللايف من CoinGecko
    params = {
        "ids": coin,
        "vs_currencies": "usd",
        "include_24hr_change": "true",
        "include_24hr_vol": "true",
    }
    resp = httpx.get(COINGECKO_URL, params=params, timeout=10.0)
    resp.raise_for_status()
    payload = resp.json()

    if coin not in payload:
        raise ValueError(f"Coin '{coin}' not found on CoinGecko")

    raw = payload[coin]
    data = {
        "coin": coin,
        "price_usd": float(raw["usd"]),
        "change_24h_pct": float(raw.get("usd_24h_change", 0.0)),
        "volume_24h_usd": float(raw.get("usd_24h_vol", 0.0)),
        "cached": False,
    }
    _CACHE[coin] = (now, data)
    return data


if __name__ == "__main__":
    print("Call 1 (LIVE):", fetch_live_coin("bitcoin"))
    print("Call 2 (CACHE):", fetch_live_coin("bitcoin"))
    print("Call 3 (LIVE):", fetch_live_coin("solana"))
