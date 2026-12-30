from pydantic import BaseModel, Field


class RiskReport(BaseModel):
    coin: str
    price_usd: float
    change_24h_pct: float
    volume_24h_usd: float
    risk_score: int = Field(ge=0, le=100)
    risk_level: str  # LOW | MEDIUM | HIGH
    alert: bool
    summary: str


def analyze_coin_risk(
    coin: str,
    price_usd: float,
    change_24h_pct: float,
    volume_24h_usd: float,
) -> RiskReport:
    score = 15
    abs_move = abs(change_24h_pct)
    if abs_move >= 10:
        score += 55
    elif abs_move >= 5:
        score += 35
    elif abs_move >= 2:
        score += 15

    if volume_24h_usd < 50_000_000:
        score += 20

    score = min(100, score)

    if score >= 70:
        level, alert = "HIGH", True
    elif score >= 40:
        level, alert = "MEDIUM", False
    else:
        level, alert = "LOW", False

    direction = "up" if change_24h_pct >= 0 else "down"
    summary = (
        f"{coin.upper()} moved {direction} {abs_move:.2f}% in 24h "
        f"(${price_usd:,.2f}). Risk is {level} ({score}/100)."
    )

    return RiskReport(
        coin=coin.lower(),
        price_usd=round(price_usd, 4),
        change_24h_pct=round(change_24h_pct, 2),
        volume_24h_usd=round(volume_24h_usd, 2),
        risk_score=score,
        risk_level=level,
        alert=alert,
        summary=summary,
    )


if __name__ == "__main__":
    print(analyze_coin_risk("bitcoin", 95000.0, 6.8, 35_000_000_000).model_dump_json(indent=2))
    print(analyze_coin_risk("smallcoin", 0.42, -12.5, 8_000_000).model_dump_json(indent=2))
