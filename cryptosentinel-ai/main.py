import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from fastapi.responses import FileResponse, JSONResponse

from market_client import (
    MARKETS,
    TIMEFRAME_MAP,
    fetch_coin_chart,
    fetch_coin_metrics,
    fetch_market_news,
    fetch_market_radar,
    get_asset_info,
    get_live_markets,
    search_assets,
)
from risk_engine import analyze_coin_risk

BASE_DIR = Path(__file__).resolve().parent
AI_CACHE_TTL_SECONDS = 600
FALLBACK_CACHE_TTL_SECONDS = 45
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
    title="MarketSentinel AI",
    description="Multi-Market AI Intelligence: Crypto, Stocks, Forex & News-Linked Analysis",
    version="17.0.0",
)


def _round_price(value: float, reference: float) -> float:
    if reference < 0.0001:
        return round(float(value), 8)
    if reference < 0.01:
        return round(float(value), 6)
    if reference < 10:
        return round(float(value), 4)
    return round(float(value), 2)


def _fmt_price(value: float, reference: float, market: str = "crypto") -> str:
    v = float(value)
    prefix = "" if market == "forex" and reference < 10 else "$"
    if reference < 0.0001:
        return f"{prefix}{v:.8f}"
    if reference < 0.01:
        return f"{prefix}{v:.6f}"
    if reference < 10:
        return f"{prefix}{v:.4f}"
    return f"{prefix}{v:,.2f}"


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
    label: str,
    market: str,
    price: float,
    change_24h: float,
    change_tf: float,
    support: float,
    resistance: float,
    risk_score: int,
    indicators: Dict[str, Any],
    news_items: List[Dict[str, str]],
    lang: str,
    tf_label: str,
    note: str = "",
) -> Dict[str, Any]:
    span = max(resistance - support, price * 0.025)
    rsi = indicators.get("rsi_14", 50.0)
    above_sma = indicators.get("above_sma20", True)
    if change_tf >= 2.0 and change_24h >= 0:
        trend = "BULLISH"
    elif change_tf <= -2.0 and change_24h < 0:
        trend = "BEARISH"
    else:
        trend = "NEUTRAL"

    bearish_target = _round_price(max(support * 0.985, price - span * 0.52), price)
    base_target = _round_price((price + resistance) / 2 if trend == "BULLISH" else (price + support) / 2, price)
    bullish_target = _round_price(resistance + span * 0.35, price)
    sup_str = _fmt_price(support, price, market)
    res_str = _fmt_price(resistance, price, market)
    top_news = news_items[0]["title"] if news_items else ""

    if lang == "ar":
        trend_ar = {"BULLISH": "صاعد", "BEARISH": "هابط", "NEUTRAL": "عرضي / متوازن"}[trend]
        summary = (
            f"يتحرك {label} على فريم ({tf_label}) في اتجاه {trend_ar} بتغيّر {change_tf:+.2f}% "
            f"ومؤشر قوة نسبية RSI عند {rsi} ({'أعلى' if above_sma else 'أسفل'} متوسط 20). "
            f"أقرب دعم {sup_str} ومقاومة {res_str}."
        )
        if top_news:
            summary += f" آخر خبر مؤثر بالسوق: «{top_news}»."
        if note:
            summary += f" ({note})"
        factors = [
            f"الزخم الحالي: {'إيجابي فوق SMA 20' if above_sma else 'ضغط بيعي تحت SMA 20'} | RSI: {rsi}.",
            f"التغيّر اليومي: {change_24h:+.2f}% | على الفريم: {change_tf:+.2f}%.",
            f"ارتباط الأخبار: {'تم رصد أخبار نشطة تؤثر على معنويات السوق' if top_news else 'لا توجد أخبار عاجلة حاليًا'}.",
        ]
        timeframe = f"فريم {tf_label} (تقدير فني)"
        disclaimer = "تحليل فني تقديري لأغراض تعليمية فقط وليس نصيحة مالية."
    else:
        summary = (
            f"{label} trades with a {trend.lower()} bias on {tf_label} ({change_tf:+.2f}%), "
            f"RSI(14) at {rsi} ({'above' if above_sma else 'below'} SMA 20), "
            f"between support {sup_str} and resistance {res_str}."
        )
        if top_news:
            summary += f" Latest market headline: \"{top_news}\"."
        if note:
            summary += f" ({note})"
        factors = [
            f"Momentum: {'Above SMA 20' if above_sma else 'Below SMA 20'} | RSI(14): {rsi}.",
            f"Daily change: {change_24h:+.2f}% | Timeframe: {change_tf:+.2f}%.",
            f"News link: {'Active headlines factored into sentiment' if top_news else 'No breaking headline right now'}.",
        ]
        timeframe = f"{tf_label} Horizon (Technical Estimate)"
        disclaimer = "Educational technical estimate only — not financial advice."

    return {
        "source": "technical_fallback",
        "model": "Rule-Based S/R + News Engine",
        "trend": trend,
        "summary": summary,
        "support_target": _round_price(support, price),
        "resistance_target": _round_price(resistance, price),
        "bearish_target": bearish_target,
        "base_target": base_target,
        "bullish_target": bullish_target,
        "timeframe": timeframe,
        "key_factors": factors,
        "indicators": indicators,
        "disclaimer": disclaimer,
    }


async def _call_gemini_analysis(
    label: str,
    market: str,
    price: float,
    change_24h: float,
    volume_24h: float,
    change_tf: float,
    support: float,
    resistance: float,
    avg_price: float,
    risk_score: int,
    risk_level: str,
    indicators: Dict[str, Any],
    news_items: List[Dict[str, str]],
    lang: str,
    tf: str,
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        note = (
            "أضف GEMINI_API_KEY في Vercel لتفعيل تحليل Gemini المباشر"
            if lang == "ar"
            else "Add GEMINI_API_KEY in Vercel to enable live Gemini AI analysis"
        )
        return _build_fallback_analysis(
            label, market, price, change_24h, change_tf, support, resistance, risk_score, indicators, news_items, lang, tf.upper(), note
        )

    headlines_block = "\n".join(
        f"- [{n.get('source', 'News')}] {n.get('title', '')}" for n in news_items[:5]
    ) or "- No recent headlines available"

    language_name = "Arabic (clear crisp style)" if lang == "ar" else "English"
    prompt = f"""
You are a disciplined multi-market analyst covering Crypto, Stocks, and Forex.
Connect BOTH the live price metrics AND the latest market news headlines below for {label} ({market.upper()}) on the {tf.upper()} timeframe.
Return STRICT valid JSON with NO markdown fences.

Live metrics:
- Current price: {_fmt_price(price, price, market)}
- Daily change (%): {change_24h:.2f}
- Reported volume: {volume_24h:,.0f}
- Timeframe ({tf.upper()}) change (%): {change_tf:.2f}
- Support: {_fmt_price(support, price, market)} | Resistance: {_fmt_price(resistance, price, market)}
- RSI(14): {indicators.get('rsi_14')} | SMA(20): {_fmt_price(indicators.get('sma_20', avg_price), price, market)}
- Risk score (0-100): {risk_score} ({risk_level})

Latest market news headlines:
{headlines_block}

Rules:
- Write all text in {language_name}.
- Explicitly mention how the news headlines could influence the price.
- Never promise guaranteed returns, never issue buy/sell recommendations or financial advice, and never promote, name, or recommend any broker, exchange, trading platform, or referral link. Frame all targets strictly as educational technical scenarios.
- Keep summary to 2-3 crisp sentences.
- JSON schema:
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

    async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=3.0)) as client:
        for model in GEMINI_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = await client.post(url, headers=headers, json=body)
                if resp.status_code in (429, 500, 502, 503, 504, 404):
                    continue
                resp.raise_for_status()
                candidates = (resp.json() or {}).get("candidates") or []
                if not candidates:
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
                    "bearish_target": _round_price(parsed.get("bearish_target", support * 0.985), price),
                    "base_target": _round_price(parsed.get("base_target", price), price),
                    "bullish_target": _round_price(parsed.get("bullish_target", resistance * 1.03), price),
                    "timeframe": str(parsed.get("timeframe", tf.upper())),
                    "key_factors": [str(f) for f in (parsed.get("key_factors") or [])[:3]],
                    "indicators": indicators,
                    "disclaimer": str(parsed.get("disclaimer", "")),
                }
            except Exception:
                continue

    return _build_fallback_analysis(
        label,
        market,
        price,
        change_24h,
        change_tf,
        support,
        resistance,
        risk_score,
        indicators,
        news_items,
        lang,
        tf.upper(),
        "تحليل فني احتياطي مؤقت" if lang == "ar" else "Temporary technical fallback",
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
    return {"status": "ok", "service": "MarketSentinel AI", "version": "17.0.0"}


@app.get("/markets")
async def list_markets():
    data = await get_live_markets()
    return JSONResponse(content=data)

@app.get("/search")
async def search_market_assets(market: str = Query(default="crypto"), q: str = Query(default="")):
    items = await search_assets(market, q)
    return JSONResponse(content={"market": market, "q": q, "items": items})


_TRANSLATE_CACHE: Dict[str, str] = {}

async def _translate_en_to_ar(text: str, client: httpx.AsyncClient) -> str:
    if not text:
        return text
    if text in _TRANSLATE_CACHE:
        return _TRANSLATE_CACHE[text]
    try:
        resp = await client.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "en", "tl": "ar", "dt": "t", "q": text},
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], list):
                translated = "".join(part[0] for part in data[0] if isinstance(part, list) and part and part[0])
                if translated.strip():
                    _TRANSLATE_CACHE[text] = translated.strip()
                    return _TRANSLATE_CACHE[text]
    except Exception:
        pass
    return text

@app.get("/news/{market}")
async def market_news(market: str, lang: str = Query(default="ar", pattern="^(ar|en)$")):
    items = await fetch_market_news(market)
    if lang == "ar" and items:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.5, connect=2.0)) as client:
            titles = await asyncio.gather(*[_translate_en_to_ar(it.get("title", ""), client) for it in items[:6]])
        translated_items = []
        for idx, it in enumerate(items[:6]):
            translated_items.append({**it, "title": titles[idx] if idx < len(titles) else it.get("title", "")})
        return JSONResponse(content={"market": market, "lang": lang, "items": translated_items})
    return JSONResponse(content={"market": market, "lang": lang, "items": items[:6]})


@app.get("/config")
async def public_config():
    return {
        "has_gemini": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "mode": "educational_readonly",
    }


@app.get("/analyze/{asset_id}")
async def analyze_asset(asset_id: str):
    start = time.perf_counter()
    try:
        metrics = await fetch_coin_metrics(asset_id)
        report = analyze_coin_risk(
            coin=metrics["coin"],
            price_usd=metrics["price_usd"],
            change_24h_pct=metrics["change_24h_pct"],
            volume_24h_usd=max(metrics["volume_24h_usd"], 100000.0),
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        payload = report.model_dump()
        payload.update(
            {
                "cached": metrics["cached"],
                "latency_ms": latency_ms,
                "volume_24h_usd": metrics["volume_24h_usd"],
                "day_high": metrics.get("day_high", metrics["price_usd"]),
                "day_low": metrics.get("day_low", metrics["price_usd"]),
                "provider": metrics.get("provider", "yahoo"),
                "market": metrics.get("market", "crypto"),
                "label": metrics.get("label", asset_id.upper()),
            }
        )
        return JSONResponse(content=payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/chart/{asset_id}")
async def asset_chart(asset_id: str, tf: str = Query(default="1d")):
    tf_key = tf.strip().lower()
    if tf_key not in TIMEFRAME_MAP:
        tf_key = "1d"
    try:
        chart = await fetch_coin_chart(asset_id, timeframe=tf_key)
        return JSONResponse(content=chart)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/ai-analysis/{asset_id}")
async def asset_ai_analysis(
    asset_id: str,
    lang: str = Query(default="ar", pattern="^(ar|en)$"),
    tf: str = Query(default="1d"),
):
    info = get_asset_info(asset_id)
    key = info["id"]
    tf_key = tf.strip().lower()
    if tf_key not in TIMEFRAME_MAP:
        tf_key = "1d"
    cache_key = f"{key}:{lang}:{tf_key}"
    now = time.time()

    cached = _AI_CACHE.get(cache_key)
    if cached:
        ttl = AI_CACHE_TTL_SECONDS if cached["data"].get("source") == "gemini" else FALLBACK_CACHE_TTL_SECONDS
        if (now - cached["ts"]) < ttl:
            return JSONResponse(content={**cached["data"], "cached": True})

    try:
        async def _safe_news():
            try:
                return await asyncio.wait_for(fetch_market_news(info["market"]), timeout=2.5)
            except Exception:
                return []

        metrics, chart, news_items = await asyncio.gather(
            fetch_coin_metrics(key),
            fetch_coin_chart(key, timeframe=tf_key),
            _safe_news(),
        )
        report = analyze_coin_risk(
            coin=key,
            price_usd=metrics["price_usd"],
            change_24h_pct=metrics["change_24h_pct"],
            volume_24h_usd=max(metrics["volume_24h_usd"], 100000.0),
        )
        ai_result = await _call_gemini_analysis(
            label=info["label"],
            market=info["market"],
            price=metrics["price_usd"],
            change_24h=metrics["change_24h_pct"],
            volume_24h=metrics["volume_24h_usd"],
            change_tf=chart["change_pct"],
            support=chart["support"],
            resistance=chart["resistance"],
            avg_price=chart["avg_price"],
            risk_score=report.risk_score,
            risk_level=report.risk_level,
            indicators=chart.get("indicators", {}),
            news_items=news_items,
            lang=lang,
            tf=tf_key,
        )
        _AI_CACHE[cache_key] = {"ts": now, "data": ai_result}
        return JSONResponse(content={**ai_result, "cached": False})
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/manifest.json", include_in_schema=False)
async def serve_manifest():
    p = BASE_DIR / "manifest.json"
    if not p.exists():
        raise HTTPException(status_code=404, detail="manifest.json not found")
    return FileResponse(p, media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
async def serve_sw():
    p = BASE_DIR / "sw.js"
    if not p.exists():
        raise HTTPException(status_code=404, detail="sw.js not found")
    return FileResponse(p, media_type="application/javascript")


@app.get("/radar")
async def market_radar():
    data = await fetch_market_radar()
    return JSONResponse(content=data)


class AskAiRequest(BaseModel):
    asset_id: str
    question: str
    lang: str = "ar"
    tf: str = "1d"
    history: List[Dict[str, str]] = []


def _parse_local_actions(q_raw: str) -> List[Dict[str, Any]]:
    """Fast bilingual intent parser so site commands execute INSTANTLY with or without GEMINI_API_KEY."""
    q = q_raw.strip().lower()
    actions: List[Dict[str, Any]] = []

    # Theme switching
    if any(w in q for w in ("ابيض", "أبيض", "light", "نهاري", "فاتح")):
        actions.append({"type": "set_theme", "value": "light"})
    elif any(w in q for w in ("ازرق", "أزرق", "blue", "midnight", "كلاسيك")):
        actions.append({"type": "set_theme", "value": "midnight"})
    elif any(w in q for w in ("اسود", "أسود", "dark", "ليلي", "مظلم", "غامق")):
        actions.append({"type": "set_theme", "value": "dark"})

    # Language switching
    if any(w in q for w in ("انجليزي", "انجلش", "english", "بالانجليزي", "switch to en", "turn en")):
        actions.append({"type": "set_lang", "value": "en"})
    elif any(w in q for w in ("عربي", "العربي", "arabic", "بالعربي", "switch to ar")):
        actions.append({"type": "set_lang", "value": "ar"})

    # Expand / collapse chart
    if any(w in q for w in ("كبر الشارت", "كبّر الشارت", "تكبير", "expand", "fullscreen", "مربع الشارت")):
        actions.append({"type": "set_expand", "value": True})
    elif any(w in q for w in ("صغر الشارت", "صغّر الشارت", "تصغير", "collapse", "shrink")):
        actions.append({"type": "set_expand", "value": False})

    # Chart type
    if any(w in q for w in ("هايكين", "heikin", "هيكين")):
        actions.append({"type": "set_chart_type", "value": "heikin"})
    elif any(w in q for w in ("شموع", "شمعه", "شمعة", "candle")):
        actions.append({"type": "set_chart_type", "value": "candles"})
    elif any(w in q for w in ("مساحه", "مساحة", "area")):
        actions.append({"type": "set_chart_type", "value": "area"})
    elif any(w in q for w in ("خط ", "خطي", "line chart", "switch to line", "الخط")):
        actions.append({"type": "set_chart_type", "value": "line"})

    # Timeframes
    if any(w in q for w in ("اقصى", "أقصى", "max", "الكل")):
        actions.append({"type": "set_tf", "value": "max"})
    elif any(w in q for w in ("سنه", "سنة", "1y", "year", "yearly", "عام")):
        actions.append({"type": "set_tf", "value": "1y"})
    elif any(w in q for w in ("شهر", "1mo", "month", "monthly")):
        actions.append({"type": "set_tf", "value": "1mo"})
    elif any(w in q for w in ("اسبوع", "أسبوع", "1w", "week", "weekly")):
        actions.append({"type": "set_tf", "value": "1w"})
    elif any(w in q for w in ("نص ساعه", "نص ساعة", "30m", "30 min", "half hour")):
        actions.append({"type": "set_tf", "value": "30m"})
    elif any(w in q for w in ("دقيقه", "دقيقة", "1m", "1 min", "minute")):
        actions.append({"type": "set_tf", "value": "1m"})
    elif any(w in q for w in ("ساعه", "ساعة", "1h", "hour", "hourly")):
        actions.append({"type": "set_tf", "value": "1h"})
    elif any(w in q for w in ("فريم يوم", "يومي", "1d", "daily", "day chart")):
        actions.append({"type": "set_tf", "value": "1d"})

    # Overlays & AI Forecast
    turn_off = any(w in q for w in ("اطفي", "أطفي", "اخفي", "أخفي", "شل", "شيل", "وقف", "hide", "disable", "turn off", "remove"))
    if any(w in q for w in ("ema 20", "ema20", "متوسط 20", "ايميا 20")):
        actions.append({"type": "set_overlay", "key": "ema20", "value": not turn_off})
    if any(w in q for w in ("ema 50", "ema50", "متوسط 50", "ايميا 50")):
        actions.append({"type": "set_overlay", "key": "ema50", "value": not turn_off})
    if any(w in q for w in ("boll", "bollinger", "بولنجر", "بولينجر")):
        actions.append({"type": "set_overlay", "key": "boll", "value": not turn_off})
    if any(w in q for w in ("توقع", "توقّع", "forecast", "مسار المستقبل", "مستقبل")):
        actions.append({"type": "set_forecast", "value": not turn_off})

    # Favorites
    if any(w in q for w in ("مفضله", "مفضلة", "نجمه", "نجمة", "favorite", "watchlist", "save this")):
        actions.append({"type": "toggle_favorite"})

    # Market / Asset switching shortcuts
    asset_shortcuts = [
        (("بيتكوين", "بتكوين", "btc", "bitcoin"), "crypto", "bitcoin"),
        (("ايثيريوم", "إيثيريوم", "eth", "ethereum", "ايث"), "crypto", "ethereum"),
        (("سولانا", "sol", "solana"), "crypto", "solana"),
        (("اكس ار بي", "xrp", "ripple", "ريبل"), "crypto", "ripple"),
        (("باينانس", "bnb"), "crypto", "binancecoin"),
        (("دوج", "doge", "dogecoin"), "crypto", "dogecoin"),
        (("كاردانو", "ada", "cardano"), "crypto", "cardano"),
        (("انفيديا", "إنفيديا", "nvda", "nvidia"), "stocks", "nvda"),
        (("ابل", "آبل", "aapl", "apple"), "stocks", "aapl"),
        (("تسلا", "tsla", "tesla"), "stocks", "tsla"),
        (("مايكروسوفت", "msft", "microsoft"), "stocks", "msft"),
        (("امازون", "أمازون", "amzn", "amazon"), "stocks", "amzn"),
        (("جوجل", "googl", "google"), "stocks", "googl"),
        (("ميتا", "meta", "facebook"), "stocks", "meta"),
        (("ذهب", "الذهب", "gold", "xau"), "forex", "gold"),
        (("فضه", "فضة", "silver", "xag"), "forex", "silver"),
        (("نفط", "بترول", "oil", "wti"), "forex", "oil"),
        (("يورو دولار", "eurusd", "eur/usd"), "forex", "eurusd"),
        (("جنيه مصري", "egp", "usd/egp", "usdegp", "دولار مصري"), "forex", "usdegp"),
    ]
    for kws, mkt, aid in asset_shortcuts:
        if any(kw in q for kw in kws):
            actions.append({"type": "open_asset", "market": mkt, "asset_id": aid})
            break
    else:
        if any(w in q for w in ("سوق الكريبتو", "الكريبتو", "crypto market")):
            actions.append({"type": "set_market", "value": "crypto"})
        elif any(w in q for w in ("سوق الاسهم", "سوق الأسهم", "الاسهم", "الأسهم", "stock market", "stocks")):
            actions.append({"type": "set_market", "value": "stocks"})
        elif any(w in q for w in ("سوق الفوركس", "الفوركس", "فوركس", "forex market", "forex")):
            actions.append({"type": "set_market", "value": "forex"})

    return actions


@app.post("/ask-ai")
async def ask_ai_about_chart(payload: AskAiRequest):
    q = payload.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Question is required")
    lang = "en" if payload.lang == "en" else "ar"
    tf_key = payload.tf.strip().lower()
    if tf_key not in TIMEFRAME_MAP:
        tf_key = "1d"
    info = get_asset_info(payload.asset_id)
    key = info["id"]

    local_actions = _parse_local_actions(q)

    async def _safe_news():
        try:
            return await asyncio.wait_for(fetch_market_news(info["market"]), timeout=2.5)
        except Exception:
            return []

    metrics, chart, news_items = await asyncio.gather(
        fetch_coin_metrics(key),
        fetch_coin_chart(key, timeframe=tf_key),
        _safe_news(),
    )
    price = metrics["price_usd"]
    sup = chart["support"]
    res = chart["resistance"]
    ind = chart.get("indicators", {})
    rsi = ind.get("rsi_14", 50.0)
    above_sma = ind.get("above_sma20", True)
    top_headline = news_items[0]["title"] if news_items else "No major breaking headline"
    price_s = _fmt_price(price, price, info["market"])
    sup_s = _fmt_price(sup, price, info["market"])
    res_s = _fmt_price(res, price, info["market"])

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        hist_text = "\n".join(
            f"{m.get('role','user')}: {m.get('text','')}" for m in (payload.history or [])[-6:]
        )
        prompt = f"""
You are MarketSentinel AI — a sharp, conversational, bilingual (Arabic & English) educational market-analytics & site-control assistant embedded inside a read-only analytics dashboard. IMPORTANT: Never give financial advice, buy/sell commands, or guaranteed return claims, and never promote or suggest any broker, exchange, trading platform, or referral link.
You can answer ANY question freely AND trigger website actions when asked!

Current live dashboard state:
- Asset: {info['label']} ({info['market'].upper()}) | Timeframe: {tf_key.upper()}
- Live price: {price_s} | Daily change: {metrics['change_24h_pct']:+.2f}% | Timeframe change: {chart['change_pct']:+.2f}%
- Support: {sup_s} | Resistance: {res_s} | RSI(14): {rsi} | Above SMA(20): {above_sma}
- Latest headline: {top_headline}

Recent conversation:
{hist_text}

User message: {q}

Available optional actions (return [] if user is only asking a question):
- {{"type":"open_asset","market":"crypto"|"stocks"|"forex","asset_id":"bitcoin"|"ethereum"|"solana"|"nvda"|"aapl"|"tsla"|"gold"|"eurusd"|"usdegp"|...}}
- {{"type":"set_market","value":"crypto"|"stocks"|"forex"}}
- {{"type":"set_tf","value":"1m"|"30m"|"1h"|"1d"|"1w"|"1mo"|"1y"|"max"}}
- {{"type":"set_chart_type","value":"area"|"line"|"candles"|"heikin"}}
- {{"type":"set_overlay","key":"ema20"|"ema50"|"boll","value":true|false}}
- {{"type":"set_forecast","value":true|false}}
- {{"type":"set_theme","value":"dark"|"light"|"midnight"}}
- {{"type":"set_lang","value":"ar"|"en"}}
- {{"type":"set_expand","value":true|false}}
- {{"type":"toggle_favorite"}}

Return STRICT JSON ONLY (no markdown fences):
{{"answer":"reply in the SAME language the user just wrote (Arabic or English)","actions":[...]}}
""".strip()
        body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.45}}
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        async with httpx.AsyncClient(timeout=httpx.Timeout(9.0, connect=3.0)) as client:
            for model in GEMINI_MODELS:
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                    resp = await client.post(url, headers=headers, json=body)
                    if resp.status_code in (429, 500, 502, 503, 504, 404):
                        continue
                    resp.raise_for_status()
                    cands = (resp.json() or {}).get("candidates") or []
                    if not cands:
                        continue
                    parts = cands[0].get("content", {}).get("parts") or []
                    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                    if text:
                        try:
                            parsed = _extract_json_block(text)
                            ans_txt = str(parsed.get("answer", "")).strip() or text
                            acts = parsed.get("actions") if isinstance(parsed.get("actions"), list) else local_actions
                        except Exception:
                            ans_txt = text
                            acts = local_actions
                        return JSONResponse(content={"answer": ans_txt, "actions": acts, "source": "gemini", "model": model})
                except Exception:
                    continue

    # Smart action-aware fallback when GEMINI_API_KEY is not configured yet
    user_is_ar = any("\u0600" <= ch <= "\u06ff" for ch in q) or (lang == "ar" and not q.isascii())
    if local_actions:
        ans = (
            "تمام، نفّذت طلبك على الموقع فوراً! ⚡ (لو عايز دردشة مفتوحة أذكى في أي موضوع، ضيف مفتاح GEMINI_API_KEY.)"
            if user_is_ar
            else "Done — I executed that right on your dashboard! ⚡ (Add GEMINI_API_KEY for full open-ended AI chat.)"
        )
        return JSONResponse(content={"answer": ans, "actions": local_actions, "source": "action_engine", "model": "Intent Agent"})

    if user_is_ar:
        ans = (
            f"على شارت {info['label']} ({tf_key.upper()}) السعر الحالي {price_s} ({metrics['change_24h_pct']:+.2f}%)، "
            f"والـ RSI عند {rsi}، الدعم {sup_s} والمقاومة {res_s}. "
            f"تقدر تقولي أوامر مباشرة زي: «افتح الذهب»، «شغّل الشموع»، «فعّل EMA 20»، «حوّل أبيض»، «ارسم توقع AI»! "
            f"(وللإجابة الذكية المفتوحة على أي سؤال، شغّل GEMINI_API_KEY.)"
        )
    else:
        ans = (
            f"{info['label']} ({tf_key.upper()}) is at {price_s} ({metrics['change_24h_pct']:+.2f}%), "
            f"RSI(14) at {rsi}, support {sup_s}, resistance {res_s}. "
            f"Try live commands like: 'Open Gold', 'Switch to candles', 'Enable EMA 20', 'Light theme', 'Show AI forecast'! "
            f"(Add GEMINI_API_KEY for full open-ended AI conversations.)"
        )
    return JSONResponse(content={"answer": ans, "actions": [], "source": "technical_fallback", "model": "Rule-Based"})
