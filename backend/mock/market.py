from datetime import timedelta
from math import sin

from backend.mock.risk import MOCK_DATE

MARKET_CONFIG = {
    "kospi": {
        "name": "KOSPI",
        "unit": "point",
        "base": 2640.0,
        "amplitude": 180.0,
    },
    "nasdaq": {
        "name": "NASDAQ",
        "unit": "point",
        "base": 19000.0,
        "amplitude": 1200.0,
    },
    "usdkrw": {
        "name": "원/달러 환율",
        "unit": "KRW",
        "base": 1400.0,
        "amplitude": 60.0,
    },
    "vix": {
        "name": "VIX",
        "unit": "point",
        "base": 23.84,
        "amplitude": 8.0,
    },
}

def generate_market_history(symbol: str, days: int = 1095):
    config = MARKET_CONFIG[symbol]
    data = []

    for offset in range(days - 1, -1, -1):
        current_date = MOCK_DATE - timedelta(days=offset)

        if current_date.weekday() >= 5:
            continue

        value = round(
            config["base"]
            + config["amplitude"] * sin(offset / 30)
            + config["amplitude"] * 0.2 * sin(offset / 7),
            2,
        )

        data.append({
            "date": current_date,
            "value": value,
        })

    return data

MOCK_MARKET_HISTORY = {
    symbol: generate_market_history(symbol)
    for symbol in MARKET_CONFIG
}

def generate_market_today():
    data = []

    for symbol, config in MARKET_CONFIG.items():
        history = MOCK_MARKET_HISTORY[symbol]

        latest = history[-1]
        previous = history[-2]

        change = round(
            latest["value"] - previous["value"],
            2,
        )

        change_rate = round(
            change / previous["value"] * 100,
            2,
        )

        data.append({
            "symbol": symbol,
            "name": config["name"],
            "date": latest["date"],
            "value": latest["value"],
            "change": change,
            "change_rate": change_rate,
            "unit": config["unit"],
        })

    return {"data": data}

MOCK_MARKET_TODAY = generate_market_today()