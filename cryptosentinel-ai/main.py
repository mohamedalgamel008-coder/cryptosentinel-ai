import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse

from market_client import fetch_coin_chart, fetch_coin_metrics
from risk_engine import analyze_coin_risk

BASE_DIR = Path(__file__).resolve().parent
AI_CACHE_TTL_SECONDS = 600
_AI_CACHE: Dict[str, Dict[str, Any]] = {}

GEMINI_MODELS: List[str] = [
    m.strip()
    for m in [
        os.getenv("GEMINI_MODEL", "").strip(),
        "gemini-helium",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
    ]
    if m.strip()
]

app = FastAPI(
    title="CryptoSentinel AI",
    description="Bilingual Real-time Crypto Risk, Chart & Gemini AI Analysis Dashboard",
    version="2.0.0",
)


def _round_price(value: float, reference: float) -> float:
    decimals = 6 if reference < 0.01 else (4 if reference < 1 else 2)
    return round(float(value), decimals)


def _extract_json_block(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _build_fallback_analysis(
    coin: str,
    price: float,
    change_24h: float,
    change_7d: float,
    support: float,
    resistance: float,
    risk_score: int,
    lang: str,
    note: str = "",
) -> Dict[str, Any]:
    """Honest rule-based technical snapshot when Gemini key isn't set or temporarily busy."""
    span = max(resistance - support, price * 0.04)
    if change_7d >= 3 and change_24h >= 0:
        trend = "BULLISH"
    elif change_7d <= -3 and change_24h < 0:
        trend = "BEARISH"
    else:
        trend = "NEUTRAL"

    bearish_target = _round_price(max(support * 0.98, price - span * 0.6), price)
    base_target = _round_price((price + resistance) / 2 if trend == "BULLISH" else (price + support) / 2, price)
    bullish_target = _round_price(resistance + span * 0.35, price)

    if lang == "ar":
        trend_ar = {"BULLISH": "صاعد", "BEARISH": "هابط", "NEUTRAL": "عرضي / متوازن"}[trend]
        summary = (
            f"تُظهر بيانات آخر 7 أيام لعملة {coin.upper()} اتجاهًا {trend_ar} "
            f"مع تغيّر أسبوعي {change_7d:+.2f}% ومستوى مخاطرة {risk_score}/100. "
            f"يتحرك السعر حاليًا بين دعم قريب عند {support:,.4g}$ ومقاومة عند {resistance:,.4g}$."
        )
        if note:
            summary += f" ({note})"
        factors = [
            f"التغيّر خلال 24 ساعة: {change_24h:+.2f}%، وخلال 7 أيام: {change_7d:+.2f}%.",
            f"منطقة الدعم الرئيسية (أدنى سعر 7 أيام): {support:,.4g}$.",
            f"منطقة المقاومة الرئيسية (أعلى سعر 7 أيام): {resistance:,.4g}$.",
        ]
        timeframe = "7–30 يوم (تقدير فني)"
        disclaimer = "هذا تحليل فني تقديري لأغراض تعليمية ومعلوماتية فقط وليس نصيحة مالية أو ضمانًا للربح."
    else:
        summary = (
            f"7-day market structure for {coin.upper()} shows a {trend.lower()} bias "
            f"({change_7d:+.2f}% weekly) with a risk score of {risk_score}/100. "
            f"Price is currently trading between 7-day support at ${support:,.4g} and resistance at ${resistance:,.4g}."
        )
        if note:
            summary += f" ({note})"
        factors = [
            f"24h change: {change_24h:+.2f}% | 7d change: {change_7d:+.2f}%.",
            f"Key 7-day support zone: ${support:,.4g}.",
            f"Key 7-day resistance zone: ${resistance:,.4g}.",
        ]
        timeframe = "7–30 Days (Technical Estimate)"
        disclaimer = "Educational technical estimate only — not financial advice or a guaranteed price target."

    return {
        "source": "technical_fallback",
        "model": "Rule-Based S/R Engine",
        "trend": trend,
        "summary": summary,
        "support_target": _round_price(support, price),
        "resistance_target": _round_price(resistance, price),
        "bearish_target": bearish_target,
        "base_target": base_target,
        "bullish_target": bullish_target,
        "timeframe": timeframe,
        "key_factors": factors,
        "disclaimer": disclaimer,
    }


async def _call_gemini_analysis(
    coin: str,
    price: float,
    change_24h: float,
    volume_24h: float,
    change_7d: float,
    support: float,
    resistance: float,
    avg_7d: float,
    risk_score: int,
    risk_level: str,
    lang: str,
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        note = "أضف مفتاح GEMINI_API_KEY في Vercel لتفعيل تحليل Gemini المباشر" if lang == "ar" else "Add GEMINI_API_KEY in Vercel env vars to enable live Gemini AI analysis"
        return _build_fallback_analysis(
            coin, price, change_24h, change_7d, support, resistance, risk_score, lang, note
        )

    language_name = "Arabic (Egyptian/Modern clear style)" if lang == "ar" else "English"
    prompt = f"""
You are a disciplined crypto market analyst. Analyze ONLY the real market metrics below for {coin.upper()} and return STRICT valid JSON with NO markdown fences and NO extra text.

Live metrics:
- Current price (USD): {price}
- 24h change (%): {change_24h:.2f}
- 24h volume (USD): {volume_24h:,.0f}
- 7d change (%): {change_7d:.2f}
- 7d average price (USD): {avg_7d}
- 7d support / low (USD): {support}
- 7d resistance / high (USD): {resistance}
- Volatility/Risk score (0-100): {risk_score} ({risk_level})

Rules:
- Write all text fields in {language_name}.
- Do NOT promise guaranteed profits. Frame targets strictly as scenario-based technical estimates anchored to the support/resistance data.
- Keep summary concise (2-3 crisp sentences).
- Return exactly this JSON schema:
{{
  "trend": "BULLISH" | "NEUTRAL" | "BEARISH",
  "summary": "string",
  "support_target": number,
  "resistance_target": number,
  "bearish_target": number,
  "base_target": number,
  "bullish_target": number,
  "timeframe": "string",
  "key_factors": ["string", "string", "string"],
  "disclaimer": "string"
}}
""".strip()

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3},
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }

    last_error = ""
    async with httpx.AsyncClient(timeout=20.0) as client:
        for model in GEMINI_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = await client.post(url, headers=headers, json=body)
                if resp.status_code in (429, 500, 502, 503, 504, 404):
                    last_error = f"{model} HTTP {resp.status_code}"
                    continue
                resp.raise_for_status()
                payload = resp.json()
                candidates = payload.get("candidates") or []
                if not candidates:
                    last_error = f"{model} empty candidates"
                    continue
                parts = candidates[0].get("content", {}).get("parts") or []
                text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                parsed = _extract_json_block(text)

                trend = str(parsed.get("trend", "NEUTRAL")).upper()
                if trend not in ("BULLISH", "NEUTRAL", "BEARISH"):
                    trend = "NEUTRAL"

                return {
                    "source": "gemini",
                    "model": model,
                    "trend": trend,
                    "summary": str(parsed.get("summary", "")).strip(),
                    "support_target": _round_price(parsed.get("support_target", support), price),
                    "resistance_target": _round_price(parsed.get("resistance_target", resistance), price),
                    "bearish_target": _round_price(parsed.get("bearish_target", support * 0.97), price),
                    "base_target": _round_price(parsed.get("base_target", price), price),
                    "bullish_target": _round_price(parsed.get("bullish_target", resistance * 1.04), price),
                    "timeframe": str(parsed.get("timeframe", "7–30 Days")),
                    "key_factors": [str(f) for f in (parsed.get("key_factors") or [])[:3]],
                    "disclaimer": str(
                        parsed.get(
                            "disclaimer",
                            "تحليل تعليمي تقديري وليس نصيحة مالية."
                            if lang == "ar"
                            else "Educational scenario estimate only — not financial advice.",
                        )
                    ),
                }
            except Exception as exc:
                last_error = f"{model}: {exc}"
                continue

    note = (
        "تعذر الاتصال بـ Gemini مؤقتًا، تم عرض التحليل الفني الاحتياطي"
        if lang == "ar"
        else f"Gemini temporarily busy ({last_error[:60]}), showing technical snapshot"
    )
    return _build_fallback_analysis(
        coin, price, change_24h, change_7d, support, resistance, risk_score, lang, note
    )


@app.get("/", include_in_schema=False)
async def serve_dashboard():
    return FileResponse(BASE_DIR / "index.html")


@app.get("/logo.png", include_in_schema=False)
async def serve_logo():
    logo_path = BASE_DIR / "logo.png"
    if not logo_path.exists():
        raise HTTPException(status_code=404, detail="logo.png not found")
    return FileResponse(logo_path, media_type="image/png")


@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "CryptoSentinel AI", "version": "2.0.0"}


@app.get("/config")
async def public_config():
    """Return ONLY non-secret public configuration flags."""
    return {
        "has_gemini": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "ib_url": os.getenv("IB_REFERRAL_URL", "").strip(),
        "ib_broker_name": os.getenv("IB_BROKER_NAME", "").strip(),
        "telegram_url": os.getenv("TELEGRAM_URL", "").strip(),
    }


@app.get("/analyze/{coin}")
async def analyze_coin(coin: str):
    start = time.perf_counter()
    try:
        metrics = await fetch_coin_metrics(coin)
        report = analyze_coin_risk(
            coin=metrics["coin"],
            price_usd=metrics["price_usd"],
            change_24h_pct=metrics["change_24h_pct"],
            volume_24h_usd=metrics["volume_24h_usd"],
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        payload = report.model_dump()
        payload.update(
            {
                "cached": metrics["cached"],
                "latency_ms": latency_ms,
                "volume_24h_usd": metrics["volume_24h_usd"],
            }
        )
        return JSONResponse(content=payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/chart/{coin}")
async def coin_chart(coin: str, days: int = Query(default=7, ge=1, le=30)):
    try:
        chart = await fetch_coin_chart(coin, days=days)
        return JSONResponse(content=chart)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/ai-analysis/{coin}")
async def coin_ai_analysis(coin: str, lang: str = Query(default="ar", pattern="^(ar|en)$")):
    coin_id = coin.strip().lower()
    cache_key = f"{coin_id}:{lang}"
    now = time.time()

    cached = _AI_CACHE.get(cache_key)
    if cached and (now - cached["ts"]) < AI_CACHE_TTL_SECONDS:
        return JSONResponse(content={**cached["data"], "cached": True})

    try:
        metrics = await fetch_coin_metrics(coin_id)
        chart = await fetch_coin_chart(coin_id, days=7)
        report = analyze_coin_risk(
            coin=metrics["coin"],
            price_usd=metrics["price_usd"],
            change_24h_pct=metrics["change_24h_pct"],
            volume_24h_usd=metrics["volume_24h_usd"],
        )
        ai_result = await _call_gemini_analysis(
            coin=coin_id,
            price=metrics["price_usd"],
            change_24h=metrics["change_24h_pct"],
            volume_24h=metrics["volume_24h_usd"],
            change_7d=chart["change_7d_pct"],
            support=chart["support_7d"],
            resistance=chart["resistance_7d"],
            avg_7d=chart["avg_7d"],
            risk_score=report.risk_score,
            risk_level=report.risk_level,
            lang=lang,
        )
        # Cache only successful Gemini responses for 10 min (don't lock out retries on fallback)
        if ai_result.get("source") == "gemini":
            _AI_CACHE[cache_key] = {"ts": now, "data": ai_result}
        return JSONResponse(content={**ai_result, "cached": False})
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
