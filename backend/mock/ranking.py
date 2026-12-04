from backend.mock.assets import MOCK_ASSETS
from backend.mock.risk import get_risk_level

def generate_asset_risks():
    data = []

    for asset_type in ("etf", "stock"):
        assets = [
            asset for asset in MOCK_ASSETS
            if asset["type"] == asset_type
        ]

        for index, asset in enumerate(assets):
            base = 10 + index * 3 if asset_type == "etf" else 50 + index * 4

            indicators = {
                "volatility": float(base + 2),
                "drawdown": float(base),
                "ma_gap": float(base - 2),
            }

            score = round(
                indicators["volatility"] * 0.40
                + indicators["drawdown"] * 0.35
                + indicators["ma_gap"] * 0.25,
                2,
            )

            data.append({
                **asset,
                "score": score,
                "level": get_risk_level(score),
                "indicators": indicators,
                "reason": "테스트용 가상 위험도 데이터",
            })

    return data

MOCK_ASSET_RISKS = generate_asset_risks()