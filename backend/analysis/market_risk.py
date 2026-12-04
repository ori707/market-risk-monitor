from math import isclose

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252
VOLATILITY_WINDOW = 20

def calculate_daily_returns(
    close: pd.Series,
) -> pd.Series:
    """일일 수익률을 계산한다."""
    return close.pct_change(fill_method=None)

def calculate_volatility(
    close: pd.Series,
    window: int = VOLATILITY_WINDOW,
) -> pd.Series:
    """연율화 변동성을 계산한다."""
    daily_returns = calculate_daily_returns(close)

    volatility = daily_returns.rolling(
        window=window,
        min_periods=window,
    ).std(ddof=1)

    return volatility * np.sqrt(TRADING_DAYS_PER_YEAR)

DRAWDOWN_WINDOW = 252

def calculate_drawdown(
    close: pd.Series,
    window: int = DRAWDOWN_WINDOW,
) -> pd.Series:
    """최근 고점 대비 하락률을 계산한다."""
    rolling_high = close.rolling(
        window=window,
        min_periods=window,
    ).max()

    return close / rolling_high - 1

MA_WINDOW = 120

def calculate_ma_deviation(
    close: pd.Series,
    window: int = MA_WINDOW,
) -> pd.Series:
    """이동평균 대비 종가 이격도를 계산한다."""
    moving_average = close.rolling(
        window=window,
        min_periods=window,
    ).mean()

    return close / moving_average - 1

FX_WINDOW = 20

def calculate_fx_change(
    exchange_rate: pd.Series,
    window: int = FX_WINDOW,
) -> pd.Series:
    """최근 N거래일 동안의 환율 상승률을 계산한다."""
    return exchange_rate.pct_change(
        periods=window,
        fill_method=None,
    )

NORMALIZATION_WINDOW = 252

def normalize_percentile(
    values: pd.Series,
    window: int = NORMALIZATION_WINDOW,
    reverse: bool = False,
) -> pd.Series:
    """최근 N거래일의 백분위 순위를 0~100점으로 변환한다."""

    if window < 2:
        raise ValueError("window must be at least 2")

    values = values.replace([np.inf, -np.inf], np.nan)

    ranks = values.rolling(
        window=window,
        min_periods=window,
    ).rank(method="average")

    scores = (ranks - 1) / (window - 1) * 100

    if reverse:
        scores = 100 - scores

    return scores

MARKET_RISK_WEIGHTS = {
    "volatility": 0.35,
    "drawdown": 0.30,
    "ma_deviation": 0.20,
    "fx_change": 0.15,
}

def calculate_weighted_score(
    volatility_score: pd.Series,
    drawdown_score: pd.Series,
    ma_deviation_score: pd.Series,
    fx_change_score: pd.Series,
) -> pd.Series:
    """정규화된 지표의 가중합을 계산한다."""

    return (
        volatility_score * MARKET_RISK_WEIGHTS["volatility"]
        + drawdown_score * MARKET_RISK_WEIGHTS["drawdown"]
        + ma_deviation_score * MARKET_RISK_WEIGHTS["ma_deviation"]
        + fx_change_score * MARKET_RISK_WEIGHTS["fx_change"]
    )

def classify_risk_level(score: float | None) -> str | None:
    """위험도 점수를 4단계 등급으로 분류한다."""

    if pd.isna(score):
        return None

    if not 0 <= score <= 100:
        raise ValueError("score must be between 0 and 100")

    # 정규화 점수의 가중합에서 경계값 바로 아래로 생기는 반올림 오차를 보정한다.
    for threshold, level in ((75, "위험"), (50, "주의"), (25, "보통")):
        if score >= threshold or isclose(score, threshold, rel_tol=0, abs_tol=1e-12):
            return level
    return "안전"

def calc_risk(
    close: pd.Series,
    exchange_rate: pd.Series,
) -> pd.DataFrame:
    """시장 위험도 지표와 종합 점수를 계산한다."""

    # 1. 입력 데이터 날짜 정렬 및 일치
    data = pd.concat(
        [
            close.rename("close"),
            exchange_rate.rename("exchange_rate"),
        ],
        axis=1,
        join="inner",
    ).sort_index()

    # 2. 원본 위험도 지표 계산
    data["volatility"] = calculate_volatility(
        data["close"]
    )

    data["drawdown"] = calculate_drawdown(
        data["close"]
    )

    data["ma_deviation"] = calculate_ma_deviation(
        data["close"]
    )

    data["fx_change"] = calculate_fx_change(
        data["exchange_rate"]
    )

    # 3. 각 지표를 0~100점으로 정규화
    data["volatility_score"] = normalize_percentile(
        data["volatility"]
    )

    data["drawdown_score"] = normalize_percentile(
        data["drawdown"],
        reverse=True,
    )

    data["ma_deviation_score"] = normalize_percentile(
        data["ma_deviation"],
        reverse=True,
    )

    data["fx_change_score"] = normalize_percentile(
        data["fx_change"]
    )

    # 4. 종합 위험도 점수 계산
    data["score"] = calculate_weighted_score(
        data["volatility_score"],
        data["drawdown_score"],
        data["ma_deviation_score"],
        data["fx_change_score"],
    )

    # 5. 위험도 등급 분류
    data["level"] = data["score"].apply(
        classify_risk_level
    )

    return data
