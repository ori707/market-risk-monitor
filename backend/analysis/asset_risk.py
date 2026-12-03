import numpy as np
import pandas as pd

from backend.analysis.market_risk import (
    calculate_volatility,
    calculate_drawdown,
    calculate_ma_deviation,
    classify_risk_level,
)

ASSET_RISK_WEIGHTS = {
    "volatility": 0.40,
    "drawdown": 0.35,
    "ma_deviation": 0.25,
}

def calculate_asset_indicators(
    close: pd.Series,
) -> pd.DataFrame:
    """개별 자산의 위험도 원시 지표를 계산한다."""

    return pd.DataFrame({
        "volatility": calculate_volatility(close),
        "drawdown": calculate_drawdown(close),
        "ma_deviation": calculate_ma_deviation(close),
    })

def extract_asset_snapshot(
    close: pd.Series,
    as_of_date: pd.Timestamp,
) -> dict[str, float] | None:
    """지정한 기준일의 자산 위험도 지표를 추출한다."""

    close = close.sort_index()
    as_of_date = pd.Timestamp(as_of_date)

    close = close.loc[close.index <= as_of_date]

    if as_of_date not in close.index:
        return None

    indicators = calculate_asset_indicators(close)

    snapshot = indicators.loc[as_of_date]

    if not np.isfinite(snapshot.to_numpy(dtype=float)).all():
        return None

    return {
        "volatility": float(snapshot["volatility"]),
        "drawdown": float(snapshot["drawdown"]),
        "ma_deviation": float(snapshot["ma_deviation"]),
    }

def normalize_cross_section(
    values: pd.Series,
    reverse: bool = False,
) -> pd.Series:
    """동일 기준일의 자산별 지표를 0~100점으로 정규화한다."""

    values = values.replace([np.inf, -np.inf], np.nan)

    valid_count = int(values.notna().sum())

    if valid_count < 2:
        return pd.Series(
            np.nan,
            index=values.index,
            dtype=float,
        )

    ranks = values.rank(method="average")

    scores = (ranks - 1) / (valid_count - 1) * 100

    if reverse:
        scores = 100 - scores

    return scores

def calculate_asset_weighted_score(
    volatility_score: pd.Series,
    drawdown_score: pd.Series,
    ma_deviation_score: pd.Series,
) -> pd.Series:
    """개별 자산의 정규화된 지표를 가중합한다."""

    return (
        volatility_score * ASSET_RISK_WEIGHTS["volatility"]
        + drawdown_score * ASSET_RISK_WEIGHTS["drawdown"]
        + ma_deviation_score * ASSET_RISK_WEIGHTS["ma_deviation"]
    )

def score_asset_group(
    snapshots: pd.DataFrame,
) -> pd.DataFrame:
    """동일 유형 자산들의 위험도 점수와 등급을 계산한다."""

    result = snapshots.copy()

    indicator_columns = [
        "volatility",
        "drawdown",
        "ma_deviation",
    ]

    result[indicator_columns] = result[
        indicator_columns
    ].replace([np.inf, -np.inf], np.nan)

    result = result.dropna(subset=indicator_columns)

    result["volatility_score"] = normalize_cross_section(
        result["volatility"],
    )

    result["drawdown_score"] = normalize_cross_section(
        result["drawdown"],
        reverse=True,
    )

    result["ma_deviation_score"] = normalize_cross_section(
        result["ma_deviation"],
        reverse=True,
    )

    result["score"] = calculate_asset_weighted_score(
        result["volatility_score"],
        result["drawdown_score"],
        result["ma_deviation_score"],
    )

    result["level"] = result["score"].map(
        classify_risk_level
    )

    return result

def rank_assets(
    scored_assets: pd.DataFrame,
    order: str = "asc",
    limit: int = 10,
) -> pd.DataFrame:
    """위험도 점수를 기준으로 자산 순위를 산출한다."""

    if order not in ("asc", "desc"):
        raise ValueError("order must be asc or desc")

    if limit < 1:
        raise ValueError("limit must be at least 1")

    result = scored_assets.dropna(
        subset=["score"]
    ).copy()

    result = result.sort_values(
        by=["score", "ticker"],
        ascending=[order == "asc", True],
    )

    result = result.head(limit).reset_index(drop=True)

    result["rank"] = np.arange(1, len(result) + 1)

    return result

def score_assets(
    prices: dict[str, pd.Series],
    assets: pd.DataFrame,
    as_of_date: pd.Timestamp,
    asset_type: str,
) -> pd.DataFrame:
    """동일 유형의 전체 자산 위험도 점수를 계산한다."""

    if asset_type not in ("stock", "etf"):
        raise ValueError("asset_type must be stock or etf")

    as_of_date = pd.Timestamp(as_of_date)

    selected_assets = assets.loc[
        assets["type"] == asset_type
    ]

    rows = []

    for asset in selected_assets.itertuples(index=False):
        ticker = asset.ticker

        if ticker not in prices:
            continue

        snapshot = extract_asset_snapshot(
            prices[ticker],
            as_of_date,
        )

        if snapshot is None:
            continue

        rows.append({
            "ticker": ticker,
            "name": asset.name,
            "type": asset_type,
            "date": as_of_date,
            **snapshot,
        })

    columns = [
        "ticker",
        "name",
        "type",
        "date",
        "volatility",
        "drawdown",
        "ma_deviation",
    ]

    snapshots = pd.DataFrame(rows, columns=columns)

    return score_asset_group(snapshots)


def calc_asset_risk(
    prices: dict[str, pd.Series],
    assets: pd.DataFrame,
    as_of_date: pd.Timestamp,
    asset_type: str,
    order: str = "asc",
    limit: int = 10,
) -> pd.DataFrame:
    """동일 유형의 자산 위험도를 계산하고 순위를 반환한다."""

    if asset_type not in ("stock", "etf"):
        raise ValueError("asset_type must be stock or etf")

    if order not in ("asc", "desc"):
        raise ValueError("order must be asc or desc")

    if limit < 1:
        raise ValueError("limit must be at least 1")

    scored_assets = score_assets(
        prices=prices,
        assets=assets,
        as_of_date=as_of_date,
        asset_type=asset_type,
    )

    return rank_assets(
        scored_assets,
        order=order,
        limit=limit,
    )