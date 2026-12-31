import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse

from market_client import TIMEFRAME_MAP, fetch_coin_chart, fetch_coin_metrics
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
    description="Bilingual Real-time Crypto Risk, Multi-Timeframe Chart & Gemini AI Analysis Dashboard",
    version="3.0.0",
)


def _round_price(value: float, reference: float) -> float:
    if reference < 0.0001:
        return round(float(value), 8)
    if reference < 0.01:
        return round(float(value), 6)
    if reference < 1:
        return round(float(value), 4)
    return round(float(value), 2)


def _fmt_price(value: float, reference: float) -> str:
    """Human-readable USD price (never scientific notation like 4.707e+04)."""
    v = float(value)
    if reference < 0.0001:
        return f"${v:.8f}"
    if reference < 0.01:
        return f"${v:.6f}"
    if reference < 1:
        return f"${v:.4f}"
    return f"${v:,.2f}"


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
    change_tf: float,
    support: float,
    resistance: float,
    risk_score: int,
    lang: str,
    tf_label: str,
    note: str = "",
) -> Dict[str, Any]:
    span = max(resistance - support, price * 0.04)
    if change_tf >= 2.5 and change_24h >= 0:
        trend = "BULLISH"
    elif change_tf <= -2.5 and change_24h < 0:
        trend = "BEARISH"
    else:
        trend = "NEUTRAL"

    bearish_target = _round_price(max(support * 0.985, price - span * 0.55), price)
    base_target = _round_price(
        (price + resistance) / 2 if trend == "BULLISH" else (price + support) / 2,
        price,
    )
    bullish_target = _round_price(resistance + span * 0.35, price)

    sup_str = _fmt_price(support, price)
    res_str = _fmt_price(resistance, price)

    if lang == "ar":
        trend_ar = {"BULLISH": "صاعد", "BEARISH": "هابط", "NEUTRAL": "عرضي / متوازن"}[trend]
        summary = (
            f"تُظهر بيانات فريم ({tf_label}) لعملة {coin.upper()} اتجاهًا {trend_ar} "
            f"مع تغيّر {change_tf:+.2f}% ومستوى مخاطرة {risk_score}/100. "
            f"يتحرك السعر حاليًا بين دعم قريب عند {sup_str} ومقاومة عند {res_str}."
        )
        if note:
            summary += f" ({note})"
        factors = [
            f"التغيّر خلال 24 ساعة: {change_24h:+.2f}% | على الفريم الحالي: {change_tf:+.2f}%.",
            f"منطقة الدعم الرئيسية: {sup_str}.",
            f"منطقة المقاومة الرئيسية: {res_str}.",
        ]
        timeframe = f"حسب فريم {tf_label} (تقدير فني)"
        disclaimer = "هذا تحليل فني تقديري لأغراض تعليمية ومعلوماتية فقط وليس نصيحة مالية أو ضمانًا للربح."
    else:
        summary = (
            f"{tf_label} market structure for {coin.upper()} shows a {trend.lower()} bias "
            f"({change_tf:+.2f}% change) with a risk score of {risk_score}/100. "
            f"Price is trading between support at {sup_str} and resistance at {res_str}."
        )
        if note:
            summary += f" ({note})"
        factors = [
            f"24h change: {change_24h:+.2f}% | Active timeframe: {change_tf:+.2f}%.",
            f"Key support zone: {sup_str}.",
            f"Key resistance zone: {res_str}.",
        ]
        timeframe = f"Based on {tf_label} range (Technical Estimate)"
        disclaimer = "Educational technical estimate only — not financial advice or a guaranteed target."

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
    change_tf: float,
    support: float,
    resistance: float,
    avg_price: float,
    risk_score: int,
    risk_level: str,
    lang: str,
    tf: str,
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        note = (
            "أضف مفتاح GEMINI_API_KEY في Vercel لتفعيل تحليل Gemini المباشر"
            if lang == "ar"
            else "Add GEMINI_API_KEY in Vercel env vars to enable live Gemini AI analysis"
        )
        return _build_fallback_analysis(
            coin, price, change_24h, change_tf, support, resistance, risk_score, lang, tf.upper(), note
        )

    language_name = "Arabic (clear natural style)" if lang == "ar" else "English"
    prompt = f"""
You are a disciplined crypto market analyst. Analyze ONLY the real market metrics below for {coin.upper()} on the {tf.upper()} timeframe and return STRICT valid JSON with NO markdown fences and NO extra text.

Live metrics:
- Current price (USD): {_fmt_price(price, price)}
- 24h change (%): {change_24h:.2f}
- 24h volume (USD): {volume_24h:,.0f}
- Active timeframe ({tf.upper()}) change (%): {change_tf:.2f}
- Average price ({tf.upper()}): {_fmt_price(avg_price, price)}
- Support / low ({tf.upper()}): {_fmt_price(support, price)}
- Resistance / high ({tf.upper()}): {_fmt_price(resistance, price)}
- Volatility/Risk score (0-100): {risk_score} ({risk_level})

Rules:
- Write all text fields in {language_name}.
- Format prices normally with $ and commas (never scientific notation).
- Do NOT promise guaranteed profits. Frame targets strictly as scenario-based technical estimates.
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

    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.3}}
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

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
                    last_error = f"{model} empty"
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
                    "bearish_target": _round_price(parsed.get("bearish_target", support * 0.98), price),
                    "base_target": _round_price(parsed.get("base_target", price), price),
                    "bullish_target": _round_price(parsed.get("bullish_target", resistance * 1.04), price),
                    "timeframe": str(parsed.get("timeframe", tf.upper())),
                    "key_factors": [str(f) for f in (parsed.get("key_factors") or [])[:3]],
                    "disclaimer": str(parsed.get("disclaimer", "")),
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
        coin, price, change_24h, change_tf, support, resistance, risk_score, lang, tf.upper(), note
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
    return {"status": "ok", "service": "CryptoSentinel AI", "version": "3.0.0"}


@app.get("/config")
async def public_config():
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
                "provider": metrics.get("provider", "binance"),
            }
        )
        return JSONResponse(content=payload)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/chart/{coin}")
async def coin_chart(coin: str, tf: str = Query(default="1d")):
    tf_key = tf.strip().lower()
    if tf_key not in TIMEFRAME_MAP:
        tf_key = "1d"
    try:
        chart = await fetch_coin_chart(coin, timeframe=tf_key)
        return JSONResponse(content=chart)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/ai-analysis/{coin}")
async def coin_ai_analysis(
    coin: str,
    lang: str = Query(default="ar", pattern="^(ar|en)$"),
    tf: str = Query(default="1d"),
):
    coin_id = coin.strip().lower()
    tf_key = tf.strip().lower()
    if tf_key not in TIMEFRAME_MAP:
        tf_key = "1d"
    cache_key = f"{coin_id}:{lang}:{tf_key}"
    now = time.time()

    cached = _AI_CACHE.get(cache_key)
    if cached and (now - cached["ts"]) < AI_CACHE_TTL_SECONDS:
        return JSONResponse(content={**cached["data"], "cached": True})

    try:
        metrics = await fetch_coin_metrics(coin_id)
        chart = await fetch_coin_chart(coin_id, timeframe=tf_key)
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
            change_tf=chart["change_pct"],
            support=chart["support"],
            resistance=chart["resistance"],
            avg_price=chart["avg_price"],
            risk_score=report.risk_score,
            risk_level=report.risk_level,
            lang=lang,
            tf=tf_key,
        )
        if ai_result.get("source") == "gemini":
            _AI_CACHE[cache_key] = {"ts": now, "data": ai_result}
        return JSONResponse(content={**ai_result, "cached": False})
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
