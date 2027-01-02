import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

import httpx

YAHOO_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
YAHOO_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline"
COINBASE_BASE = "https://api.exchange.coinbase.com"
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

PRICE_TTL_SECONDS = 2
CHART_TTL_SECONDS = 10
NEWS_TTL_SECONDS = 300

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
        {"id": "amzn", "label": "Amazon (AMZN)", "short": "AMZN", "yahoo": "AMZN", "coinbase": ""},
        {"id": "googl", "label": "Alphabet / Google (GOOGL)", "short": "GOOGL", "yahoo": "GOOGL", "coinbase": ""},
        {"id": "meta", "label": "Meta Platforms (META)", "short": "META", "yahoo": "META", "coinbase": ""},
        {"id": "tsla", "label": "Tesla (TSLA)", "short": "TSLA", "yahoo": "TSLA", "coinbase": ""},
        {"id": "brk-b", "label": "Berkshire Hathaway (BRK.B)", "short": "BRK-B", "yahoo": "BRK-B", "coinbase": ""},
        {"id": "avgo", "label": "Broadcom (AVGO)", "short": "AVGO", "yahoo": "AVGO", "coinbase": ""},
        {"id": "tsm", "label": "TSMC (TSM)", "short": "TSM", "yahoo": "TSM", "coinbase": ""},
        {"id": "lly", "label": "Eli Lilly (LLY)", "short": "LLY", "yahoo": "LLY", "coinbase": ""},
        {"id": "wmt", "label": "Walmart (WMT)", "short": "WMT", "yahoo": "WMT", "coinbase": ""},
        {"id": "jpm", "label": "JPMorgan Chase (JPM)", "short": "JPM", "yahoo": "JPM", "coinbase": ""},
        {"id": "v", "label": "Visa (V)", "short": "V", "yahoo": "V", "coinbase": ""},
        {"id": "ma", "label": "Mastercard (MA)", "short": "MA", "yahoo": "MA", "coinbase": ""},
        {"id": "unh", "label": "UnitedHealth (UNH)", "short": "UNH", "yahoo": "UNH", "coinbase": ""},
        {"id": "xom", "label": "ExxonMobil (XOM)", "short": "XOM", "yahoo": "XOM", "coinbase": ""},
        {"id": "orcl", "label": "Oracle (ORCL)", "short": "ORCL", "yahoo": "ORCL", "coinbase": ""},
        {"id": "cost", "label": "Costco (COST)", "short": "COST", "yahoo": "COST", "coinbase": ""},
        {"id": "hd", "label": "Home Depot (HD)", "short": "HD", "yahoo": "HD", "coinbase": ""},
        {"id": "pg", "label": "Procter & Gamble (PG)", "short": "PG", "yahoo": "PG", "coinbase": ""},
        {"id": "jnj", "label": "Johnson & Johnson (JNJ)", "short": "JNJ", "yahoo": "JNJ", "coinbase": ""},
        {"id": "nflx", "label": "Netflix (NFLX)", "short": "NFLX", "yahoo": "NFLX", "coinbase": ""},
        {"id": "bac", "label": "Bank of America (BAC)", "short": "BAC", "yahoo": "BAC", "coinbase": ""},
        {"id": "abbv", "label": "AbbVie (ABBV)", "short": "ABBV", "yahoo": "ABBV", "coinbase": ""},
        {"id": "ko", "label": "Coca-Cola (KO)", "short": "KO", "yahoo": "KO", "coinbase": ""},
        {"id": "crm", "label": "Salesforce (CRM)", "short": "CRM", "yahoo": "CRM", "coinbase": ""},
        {"id": "cvx", "label": "Chevron (CVX)", "short": "CVX", "yahoo": "CVX", "coinbase": ""},
        {"id": "mrk", "label": "Merck (MRK)", "short": "MRK", "yahoo": "MRK", "coinbase": ""},
        {"id": "amd", "label": "AMD (AMD)", "short": "AMD", "yahoo": "AMD", "coinbase": ""},
        {"id": "pep", "label": "PepsiCo (PEP)", "short": "PEP", "yahoo": "PEP", "coinbase": ""},
        {"id": "tmo", "label": "Thermo Fisher (TMO)", "short": "TMO", "yahoo": "TMO", "coinbase": ""},
        {"id": "acn", "label": "Accenture (ACN)", "short": "ACN", "yahoo": "ACN", "coinbase": ""},
        {"id": "csco", "label": "Cisco (CSCO)", "short": "CSCO", "yahoo": "CSCO", "coinbase": ""},
        {"id": "adbe", "label": "Adobe (ADBE)", "short": "ADBE", "yahoo": "ADBE", "coinbase": ""},
        {"id": "ibm", "label": "IBM (IBM)", "short": "IBM", "yahoo": "IBM", "coinbase": ""},
        {"id": "qcom", "label": "Qualcomm (QCOM)", "short": "QCOM", "yahoo": "QCOM", "coinbase": ""},
        {"id": "intc", "label": "Intel (INTC)", "short": "INTC", "yahoo": "INTC", "coinbase": ""},
        {"id": "txn", "label": "Texas Instruments (TXN)", "short": "TXN", "yahoo": "TXN", "coinbase": ""},
        {"id": "amat", "label": "Applied Materials (AMAT)", "short": "AMAT", "yahoo": "AMAT", "coinbase": ""},
        {"id": "now", "label": "ServiceNow (NOW)", "short": "NOW", "yahoo": "NOW", "coinbase": ""},
        {"id": "uber", "label": "Uber (UBER)", "short": "UBER", "yahoo": "UBER", "coinbase": ""},
        {"id": "pltr", "label": "Palantir (PLTR)", "short": "PLTR", "yahoo": "PLTR", "coinbase": ""},
        {"id": "arm", "label": "ARM Holdings (ARM)", "short": "ARM", "yahoo": "ARM", "coinbase": ""},
        {"id": "panw", "label": "Palo Alto Networks (PANW)", "short": "PANW", "yahoo": "PANW", "coinbase": ""},
        {"id": "crwd", "label": "CrowdStrike (CRWD)", "short": "CRWD", "yahoo": "CRWD", "coinbase": ""},
        {"id": "snow", "label": "Snowflake (SNOW)", "short": "SNOW", "yahoo": "SNOW", "coinbase": ""},
        {"id": "shop", "label": "Shopify (SHOP)", "short": "SHOP", "yahoo": "SHOP", "coinbase": ""},
        {"id": "coin", "label": "Coinbase (COIN)", "short": "COIN", "yahoo": "COIN", "coinbase": ""},
        {"id": "mstr", "label": "MicroStrategy (MSTR)", "short": "MSTR", "yahoo": "MSTR", "coinbase": ""},
        {"id": "mu", "label": "Micron (MU)", "short": "MU", "yahoo": "MU", "coinbase": ""},
        {"id": "gs", "label": "Goldman Sachs (GS)", "short": "GS", "yahoo": "GS", "coinbase": ""},
        {"id": "ms", "label": "Morgan Stanley (MS)", "short": "MS", "yahoo": "MS", "coinbase": ""},
        {"id": "blk", "label": "BlackRock (BLK)", "short": "BLK", "yahoo": "BLK", "coinbase": ""},
        {"id": "axp", "label": "American Express (AXP)", "short": "AXP", "yahoo": "AXP", "coinbase": ""},
        {"id": "c", "label": "Citigroup (C)", "short": "C", "yahoo": "C", "coinbase": ""},
        {"id": "schw", "label": "Charles Schwab (SCHW)", "short": "SCHW", "yahoo": "SCHW", "coinbase": ""},
        {"id": "pypl", "label": "PayPal (PYPL)", "short": "PYPL", "yahoo": "PYPL", "coinbase": ""},
        {"id": "dis", "label": "Disney (DIS)", "short": "DIS", "yahoo": "DIS", "coinbase": ""},
        {"id": "nke", "label": "Nike (NKE)", "short": "NKE", "yahoo": "NKE", "coinbase": ""},
        {"id": "sbux", "label": "Starbucks (SBUX)", "short": "SBUX", "yahoo": "SBUX", "coinbase": ""},
        {"id": "mcd", "label": "McDonald's (MCD)", "short": "MCD", "yahoo": "MCD", "coinbase": ""},
        {"id": "low", "label": "Lowe's (LOW)", "short": "LOW", "yahoo": "LOW", "coinbase": ""},
        {"id": "tgt", "label": "Target (TGT)", "short": "TGT", "yahoo": "TGT", "coinbase": ""},
        {"id": "cat", "label": "Caterpillar (CAT)", "short": "CAT", "yahoo": "CAT", "coinbase": ""},
        {"id": "de", "label": "Deere & Co (DE)", "short": "DE", "yahoo": "DE", "coinbase": ""},
        {"id": "hon", "label": "Honeywell (HON)", "short": "HON", "yahoo": "HON", "coinbase": ""},
        {"id": "ge", "label": "GE Aerospace (GE)", "short": "GE", "yahoo": "GE", "coinbase": ""},
        {"id": "ba", "label": "Boeing (BA)", "short": "BA", "yahoo": "BA", "coinbase": ""},
        {"id": "lmt", "label": "Lockheed Martin (LMT)", "short": "LMT", "yahoo": "LMT", "coinbase": ""},
        {"id": "rtx", "label": "RTX Corp (RTX)", "short": "RTX", "yahoo": "RTX", "coinbase": ""},
        {"id": "unp", "label": "Union Pacific (UNP)", "short": "UNP", "yahoo": "UNP", "coinbase": ""},
        {"id": "ups", "label": "UPS (UPS)", "short": "UPS", "yahoo": "UPS", "coinbase": ""},
        {"id": "fdx", "label": "FedEx (FDX)", "short": "FDX", "yahoo": "FDX", "coinbase": ""},
        {"id": "nee", "label": "NextEra Energy (NEE)", "short": "NEE", "yahoo": "NEE", "coinbase": ""},
        {"id": "t", "label": "AT&T (T)", "short": "T", "yahoo": "T", "coinbase": ""},
        {"id": "vz", "label": "Verizon (VZ)", "short": "VZ", "yahoo": "VZ", "coinbase": ""},
        {"id": "tmus", "label": "T-Mobile (TMUS)", "short": "TMUS", "yahoo": "TMUS", "coinbase": ""},
        {"id": "cmcsa", "label": "Comcast (CMCSA)", "short": "CMCSA", "yahoo": "CMCSA", "coinbase": ""},
        {"id": "pfe", "label": "Pfizer (PFE)", "short": "PFE", "yahoo": "PFE", "coinbase": ""},
        {"id": "abt", "label": "Abbott Labs (ABT)", "short": "ABT", "yahoo": "ABT", "coinbase": ""},
        {"id": "amgn", "label": "Amgen (AMGN)", "short": "AMGN", "yahoo": "AMGN", "coinbase": ""},
        {"id": "gild", "label": "Gilead Sciences (GILD)", "short": "GILD", "yahoo": "GILD", "coinbase": ""},
        {"id": "isrg", "label": "Intuitive Surgical (ISRG)", "short": "ISRG", "yahoo": "ISRG", "coinbase": ""},
        {"id": "vrtx", "label": "Vertex Pharma (VRTX)", "short": "VRTX", "yahoo": "VRTX", "coinbase": ""},
        {"id": "syk", "label": "Stryker (SYK)", "short": "SYK", "yahoo": "SYK", "coinbase": ""},
        {"id": "baba", "label": "Alibaba (BABA)", "short": "BABA", "yahoo": "BABA", "coinbase": ""},
        {"id": "sony", "label": "Sony (SONY)", "short": "SONY", "yahoo": "SONY", "coinbase": ""},
        {"id": "asml", "label": "ASML (ASML)", "short": "ASML", "yahoo": "ASML", "coinbase": ""},
        {"id": "nvo", "label": "Novo Nordisk (NVO)", "short": "NVO", "yahoo": "NVO", "coinbase": ""},
        {"id": "sap", "label": "SAP (SAP)", "short": "SAP", "yahoo": "SAP", "coinbase": ""},
        {"id": "tm", "label": "Toyota (TM)", "short": "TM", "yahoo": "TM", "coinbase": ""},
        {"id": "spy", "label": "S&P 500 ETF (SPY)", "short": "SPY", "yahoo": "SPY", "coinbase": ""},
        {"id": "qqq", "label": "Nasdaq 100 ETF (QQQ)", "short": "QQQ", "yahoo": "QQQ", "coinbase": ""},
        {"id": "dia", "label": "Dow Jones ETF (DIA)", "short": "DIA", "yahoo": "DIA", "coinbase": ""},
        {"id": "iwm", "label": "Russell 2000 ETF (IWM)", "short": "IWM", "yahoo": "IWM", "coinbase": ""},
        {"id": "gld", "label": "SPDR Gold ETF (GLD)", "short": "GLD", "yahoo": "GLD", "coinbase": ""},
        {"id": "slv", "label": "iShares Silver ETF (SLV)", "short": "SLV", "yahoo": "SLV", "coinbase": ""},
        {"id": "sofi", "label": "SoFi Technologies (SOFI)", "short": "SOFI", "yahoo": "SOFI", "coinbase": ""},
        {"id": "hood", "label": "Robinhood (HOOD)", "short": "HOOD", "yahoo": "HOOD", "coinbase": ""},
    ],
    "forex": [
        {"id": "eurusd", "label": "EUR / USD", "short": "EUR/USD", "yahoo": "EURUSD=X", "coinbase": ""},
        {"id": "gbpusd", "label": "GBP / USD", "short": "GBP/USD", "yahoo": "GBPUSD=X", "coinbase": ""},
        {"id": "usdjpy", "label": "USD / JPY", "short": "USD/JPY", "yahoo": "JPY=X", "coinbase": ""},
        {"id": "usdegp", "label": "USD / EGP", "short": "USD/EGP", "yahoo": "EGP=X", "coinbase": ""},
        {"id": "gold", "label": "Gold (XAU / USD)", "short": "XAU/USD", "yahoo": "GC=F", "coinbase": ""},
        {"id": "silver", "label": "Silver (XAG / USD)", "short": "XAG/USD", "yahoo": "SI=F", "coinbase": ""},
        {"id": "oil", "label": "Crude Oil (WTI / USD)", "short": "WTI/USD", "yahoo": "CL=F", "coinbase": ""},
        {"id": "dxy", "label": "US Dollar Index (DXY)", "short": "DXY", "yahoo": "DX-Y.NYB", "coinbase": ""},
        {"id": "usdchf", "label": "USD / CHF", "short": "USD/CHF", "yahoo": "CHF=X", "coinbase": ""},
        {"id": "audusd", "label": "AUD / USD", "short": "AUD/USD", "yahoo": "AUDUSD=X", "coinbase": ""},
        {"id": "usdcad", "label": "USD / CAD", "short": "USD/CAD", "yahoo": "CAD=X", "coinbase": ""},
        {"id": "nzdusd", "label": "NZD / USD", "short": "NZD/USD", "yahoo": "NZDUSD=X", "coinbase": ""},
        {"id": "eurgbp", "label": "EUR / GBP", "short": "EUR/GBP", "yahoo": "EURGBP=X", "coinbase": ""},
        {"id": "eurjpy", "label": "EUR / JPY", "short": "EUR/JPY", "yahoo": "EURJPY=X", "coinbase": ""},
        {"id": "gbpjpy", "label": "GBP / JPY", "short": "GBP/JPY", "yahoo": "GBPJPY=X", "coinbase": ""},
        {"id": "usdsar", "label": "USD / SAR", "short": "USD/SAR", "yahoo": "SAR=X", "coinbase": ""},
        {"id": "usdaed", "label": "USD / AED", "short": "USD/AED", "yahoo": "AED=X", "coinbase": ""},
        {"id": "natgas", "label": "Natural Gas (NG / USD)", "short": "NG/USD", "yahoo": "NG=F", "coinbase": ""},
    ],
}

# Dynamic Forex/Metal pair resolver (e.g. fx_EUR_USD, fx_XAU_USD, fx_USD_EGP)
METAL_MAP: Dict[str, str] = {
    "XAU": "GC=F",
    "XAG": "SI=F",
    "XPT": "PL=F",
    "WTI": "CL=F",
    "BZ": "BZ=F",
    "NG": "NG=F",
    "HG": "HG=F",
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
    "30m": {"interval": "30m", "range": "5d", "cg_days": "5"},
    "1h": {"interval": "60m", "range": "5d", "cg_days": "5"},
    "1d": {"interval": "1d", "range": "3mo", "cg_days": "60"},
    "1w": {"interval": "1wk", "range": "1y", "cg_days": "365"},
    "1mo": {"interval": "1d", "range": "1mo", "cg_days": "30"},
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
    if key in _DYNAMIC_CRYPTO_INDEX:
        return _DYNAMIC_CRYPTO_INDEX[key]
    if key in ASSET_INDEX:
        return ASSET_INDEX[key]
    if key.startswith("stk_"):
        sym = key[4:].upper().strip()
        return {
            "id": key,
            "label": sym,
            "short": sym,
            "yahoo": sym,
            "coinbase": "",
            "market": "stocks",
        }
    # Dynamic Forex / Metals pair: fx_BASE_QUOTE (e.g. fx_eur_egp or fx_xau_usd)
    if key.startswith("fx_"):
        parts = key.upper().split("_")
        if len(parts) == 3:
            base, quote = parts[1], parts[2]
            if base in METAL_MAP:
                return {
                    "id": key,
                    "label": f"{base} / {quote}",
                    "short": f"{base}/{quote}",
                    "yahoo": METAL_MAP[base],
                    "coinbase": "",
                    "market": "forex",
                }
            yahoo_sym = f"{base}{quote}=X" if base != quote else "DX-Y.NYB"
            return {
                "id": key,
                "label": f"{base} / {quote}",
                "short": f"{base}/{quote}",
                "yahoo": yahoo_sym,
                "coinbase": "",
                "market": "forex",
            }
    return {
        "id": key,
        "label": key.upper(),
        "short": key.upper(),
        "yahoo": f"{key.upper()}-USD",
        "coinbase": "",
        "market": "crypto",
    }


def compute_indicators(closes: List[float], current_price: float, support: float, resistance: float) -> Dict[str, Any]:
    """Compute real RSI(14), SMA(20), and distance to Support / Resistance."""
    rsi = 50.0
    if len(closes) >= 15:
        gains = []
        losses = []
        for i in range(-14, 0):
            delta = closes[i] - closes[i - 1]
            if delta >= 0:
                gains.append(delta)
                losses.append(0.0)
            else:
                gains.append(0.0)
                losses.append(-delta)
        avg_gain = sum(gains) / 14.0
        avg_loss = sum(losses) / 14.0
        if avg_loss == 0:
            rsi = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi = 100.0 - (100.0 / (1.0 + rs))

    sma20 = sum(closes[-20:]) / min(len(closes), 20) if closes else current_price
    dist_sup_pct = ((current_price - support) / current_price * 100.0) if current_price else 0.0
    dist_res_pct = ((resistance - current_price) / current_price * 100.0) if current_price else 0.0

    return {
        "rsi_14": round(rsi, 1),
        "sma_20": _round_price(sma20, current_price),
        "above_sma20": current_price >= sma20,
        "dist_support_pct": round(max(0.0, dist_sup_pct), 2),
        "dist_resistance_pct": round(max(0.0, dist_res_pct), 2),
    }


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
    info = get_asset_info(asset_id)
    key = info["id"]
    tf = timeframe.strip().lower()
    if tf not in TIMEFRAME_MAP:
        tf = "1d"

    cache_key = f"{key}:{tf}"
    now = time.time()
    cached = _CHART_CACHE.get(cache_key)
    ttl = 3 if tf in ("1m", "30m") else CHART_TTL_SECONDS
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
            vols = q.get("volume") or []
            if len(vols) < len(timestamps):
                vols = list(vols) + [0] * (len(timestamps) - len(vols))

            raw_pts = []
            for ts, o, h, l, c, v in zip(timestamps, opens, highs, lows, closes, vols):
                if None in (ts, c) or float(c) <= 0:
                    continue
                cf = float(c)
                of = float(o) if o is not None and float(o) > 0 else cf
                hf = float(h) if h is not None and float(h) > 0 else max(of, cf)
                lf = float(l) if l is not None and float(l) > 0 else min(of, cf)
                vf = float(v) if v is not None and float(v) >= 0 else 0.0
                raw_pts.append((int(ts) * 1000, of, hf, lf, cf, vf))

            if len(raw_pts) >= 2:
                step = max(1, len(raw_pts) // 110)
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
                            sum(x[5] for x in chunk),
                        )
                    )

                values = [p[4] for p in raw_pts]
                all_highs = [p[2] for p in raw_pts]
                all_lows = [p[3] for p in raw_pts]
                ref = values[-1]
                chg = ((ref - values[0]) / values[0] * 100.0) if values[0] else 0.0
                sup = _round_price(min(all_lows), ref)
                res_lvl = _round_price(max(all_highs), ref)
                indicators = compute_indicators(values, ref, sup, res_lvl)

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
                            "volume": round(float(v), 2),
                        }
                        for ts, o, h, l, c, v in sampled
                    ],
                    "support": sup,
                    "resistance": res_lvl,
                    "avg_price": _round_price(sum(values) / len(values), ref),
                    "change_pct": round(chg, 2),
                    "indicators": indicators,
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
                    source = source_el.text.strip() if source_el is not None and source_el.text else "Yahoo Finance"
                    if title and link.startswith("http"):
                        items.append({"title": title, "link": link, "source": source, "pub_date": pub[:16]})
    except Exception:
        items = []

    if items:
        _NEWS_CACHE[mkt] = {"ts": now, "items": items}
    elif cached:
        return cached["items"]
    return items


TOP100_TTL_SECONDS = 1800  # 30 minutes
_TOP100_CACHE: Dict[str, Any] = {"ts": 0.0, "items": []}
_DYNAMIC_CRYPTO_INDEX: Dict[str, Dict[str, Any]] = {}

async def fetch_top100_crypto() -> List[Dict[str, Any]]:
    """Fetch live Top 100 crypto ranked by market cap; drops coins that leave Top 100."""
    now = time.time()
    if _TOP100_CACHE["items"] and (now - _TOP100_CACHE["ts"]) < TOP100_TTL_SECONDS:
        return _TOP100_CACHE["items"]

    url = f"{COINGECKO_BASE}/coins/markets"
    params = {
        "vs_currency": "usd",
        "order": "market_cap_desc",
        "per_page": 100,
        "page": 1,
        "sparkline": "false",
    }
    try:
        async with httpx.AsyncClient(timeout=8.0, headers=_browser_headers()) as client:
            resp = await client.get(url, params=params)
            if resp.status_code == 200:
                rows = resp.json() or []
                items: List[Dict[str, Any]] = []
                new_idx: Dict[str, Dict[str, Any]] = {}
                for idx, row in enumerate(rows[:100], start=1):
                    cg_id = str(row.get("id", "")).strip().lower()
                    sym = str(row.get("symbol", "")).strip().upper()
                    name = str(row.get("name", sym)).strip()
                    if not cg_id or not sym:
                        continue
                    # Preserve curated Yahoo ticker overrides where Yahoo uses a numeric suffix
                    existing = ASSET_INDEX.get(cg_id)
                    yahoo_sym = existing["yahoo"] if existing else f"{sym}-USD"
                    coinbase_sym = existing.get("coinbase", f"{sym}-USD") if existing else f"{sym}-USD"
                    entry = {
                        "id": cg_id,
                        "rank": int(row.get("market_cap_rank") or idx),
                        "label": f"{name} ({sym})",
                        "name": name,
                        "short": sym,
                        "yahoo": yahoo_sym,
                        "coinbase": coinbase_sym,
                        "market": "crypto",
                    }
                    items.append(entry)
                    new_idx[cg_id] = entry
                if items:
                    _TOP100_CACHE["ts"] = now
                    _TOP100_CACHE["items"] = items
                    _DYNAMIC_CRYPTO_INDEX.clear()
                    _DYNAMIC_CRYPTO_INDEX.update(new_idx)
                    return items
    except Exception:
        pass

    # Fallback to last successful Top 100 or built-in list
    if _TOP100_CACHE["items"]:
        return _TOP100_CACHE["items"]
    return [
        {**item, "rank": i, "name": item["label"].split(" (")[0], "market": "crypto"}
        for i, item in enumerate(MARKETS["crypto"], start=1)
    ]

async def get_live_markets() -> Dict[str, List[Dict[str, Any]]]:
    top_crypto = await fetch_top100_crypto()
    return {
        "crypto": top_crypto,
        "stocks": MARKETS["stocks"],
        "forex": MARKETS["forex"],
    }

async def search_assets(market: str, q: str) -> List[Dict[str, Any]]:
    mkt = market.strip().lower()
    query = q.strip().lower().lstrip("#")
    if mkt == "crypto":
        top = await fetch_top100_crypto()
        if not query:
            return top[:30]
        hits = [
            it for it in top
            if query in it["short"].lower()
            or query in it["label"].lower()
            or query in it["id"].lower()
            or str(it.get("rank", "")) == query
        ]
        return hits[:25]

    if mkt == "forex":
        base_list = MARKETS["forex"]
        if not query:
            return base_list
        return [
            it for it in base_list
            if query in it["short"].lower() or query in it["label"].lower() or query in it["id"].lower()
        ][:25]

    # Stocks: search local catalog + live Yahoo Finance autocomplete!
    local = [
        it for it in MARKETS["stocks"]
        if not query or query in it["short"].lower() or query in it["label"].lower()
    ]
    if not query:
        return local[:30]

    seen = {it["yahoo"].upper() for it in local}
    results = list(local)
    try:
        async with httpx.AsyncClient(timeout=4.0, headers=_browser_headers()) as client:
            resp = await client.get(
                "https://query1.finance.yahoo.com/v1/finance/search",
                params={"q": q.strip(), "quotesCount": 12, "newsCount": 0},
            )
            if resp.status_code == 200:
                quotes = (resp.json() or {}).get("quotes") or []
                for qt in quotes:
                    sym = str(qt.get("symbol", "")).upper().strip()
                    qtype = str(qt.get("quoteType", "")).upper()
                    if not sym or sym in seen or qtype not in ("EQUITY", "ETF", "INDEX"):
                        continue
                    seen.add(sym)
                    name = str(qt.get("shortname") or qt.get("longname") or sym).strip()
                    results.append({
                        "id": f"stk_{sym.lower()}",
                        "label": f"{name} ({sym})",
                        "short": sym,
                        "yahoo": sym,
                        "coinbase": "",
                        "market": "stocks",
                    })
    except Exception:
        pass
    return results[:25]


RADAR_TTL_SECONDS = 300  # 5 minutes
_RADAR_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}

async def fetch_market_radar() -> Dict[str, Any]:
    """Fetch live Crypto Fear & Greed Index + Top 5 Gainers & Top 5 Losers (free, cached 5m)."""
    now = time.time()
    if _RADAR_CACHE["data"] and (now - _RADAR_CACHE["ts"]) < RADAR_TTL_SECONDS:
        return _RADAR_CACHE["data"]

    fng_value = 50
    fng_label = "Neutral"
    gainers: List[Dict[str, Any]] = []
    losers: List[Dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=3.0), headers=_browser_headers()) as client:
        # 1. Fear & Greed Index (alternative.me free public endpoint)
        try:
            r_fng = await client.get("https://api.alternative.me/fng/?limit=1")
            if r_fng.status_code == 200:
                rows = (r_fng.json() or {}).get("data") or []
                if rows:
                    fng_value = int(rows[0].get("value", 50))
                    fng_label = str(rows[0].get("value_classification", "Neutral"))
        except Exception:
            pass

        # 2. Top 5 Gainers & Losers from live Top 100 crypto
        try:
            r_cg = await client.get(
                f"{COINGECKO_BASE}/coins/markets",
                params={
                    "vs_currency": "usd",
                    "order": "market_cap_desc",
                    "per_page": 100,
                    "page": 1,
                    "sparkline": "false",
                    "price_change_percentage": "24h",
                },
            )
            if r_cg.status_code == 200:
                coins = r_cg.json() or []
                parsed = []
                for c in coins:
                    chg = c.get("price_change_percentage_24h")
                    if chg is None:
                        continue
                    sym = str(c.get("symbol", "")).upper()
                    cg_id = str(c.get("id", "")).lower()
                    name = str(c.get("name", sym))
                    price = float(c.get("current_price") or 0)
                    parsed.append({
                        "id": cg_id,
                        "short": sym,
                        "label": f"{name} ({sym})",
                        "price": _round_price(price, price),
                        "change_24h": round(float(chg), 2),
                    })
                if parsed:
                    by_chg = sorted(parsed, key=lambda x: x["change_24h"], reverse=True)
                    gainers = by_chg[:5]
                    losers = sorted(by_chg[-5:], key=lambda x: x["change_24h"])
        except Exception:
            pass

    data = {
        "fear_greed": {"value": fng_value, "label": fng_label},
        "gainers": gainers,
        "losers": losers,
        "updated_ts": int(now * 1000),
    }
    if gainers or losers or fng_value != 50:
        _RADAR_CACHE["ts"] = now
        _RADAR_CACHE["data"] = data
    return data
