import json
import time
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from market_client import fetch_live_coin
from risk_engine import RiskReport, analyze_coin_risk

app = FastAPI(
    title="CryptoSentinel AI",
    description="Real-time Crypto Risk & Volatility Alert API with TTL Caching",
    version="1.0.0",
)


class AnalysisResponse(RiskReport):
    cached: bool
    latency_ms: float


@app.get("/")
def serve_dashboard():
    return FileResponse("index.html")


@app.get("/logo.png")
def serve_logo():
    return FileResponse("logo.png")


@app.get("/health")
def health():
    return {"status": "ok", "service": "cryptosentinel-ai"}


@app.get("/analyze/{coin}", response_model=AnalysisResponse)
def analyze(coin: str):
    t0 = time.perf_counter()
    try:
        market = fetch_live_coin(coin)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Upstream market API failed")

    report = analyze_coin_risk(
        coin=market["coin"],
        price_usd=market["price_usd"],
        change_24h_pct=market["change_24h_pct"],
        volume_24h_usd=market["volume_24h_usd"],
    )
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    print(json.dumps({
        "event": "coin_analyzed",
        "coin": report.coin,
        "risk_level": report.risk_level,
        "cached": market["cached"],
        "latency_ms": latency_ms,
    }))

    return AnalysisResponse(
        **report.model_dump(),
        cached=market["cached"],
        latency_ms=latency_ms,
    )

