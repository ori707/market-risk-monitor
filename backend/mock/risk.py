from datetime import date, timedelta
from math import sin

MOCK_DATE = date(2026, 11, 27)

MOCK_WEIGHTS = {
    "volatility": 0.35,
    "drawdown": 0.30,
    "ma_gap": 0.20,
    "fx": 0.15,
}

def get_risk_level(score: float) -> str:
    if score >= 75:
        return "위험"
    elif score >= 50:
        return "주의"
    elif score >= 25:
        return "보통"
    else:
        return "안전"

MOCK_RISK_TODAY = {
    "ticker": "KOSPI",
    "date": MOCK_DATE,
    "score": 68.75,
    "level": "주의",
    "indicators": {
        "volatility": 85.0,
        "drawdown": 70.0,
        "ma_gap": 60.0,
        "fx": 40.0,
    },
    "weights": MOCK_WEIGHTS,
}

def generate_risk_history(days: int = 1095):
    data = []

    for offset in range(days - 1, -1, -1):
        current_date = MOCK_DATE - timedelta(days=offset)

        # 주말 제외
        if current_date.weekday() >= 5:
            continue

        score = round(
            50 + 25 * sin(offset / 17)
            + 15 * sin(offset / 7),
            2,
        )

        if offset == 0:
            score = MOCK_RISK_TODAY["score"]

        data.append({
            "date": current_date,
            "score": score,
            "level": get_risk_level(score),
        })

    return data

MOCK_RISK_HISTORY = generate_risk_history()