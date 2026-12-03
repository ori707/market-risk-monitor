from math import inf, nextafter

import numpy as np
import pandas as pd
import pytest

from backend.analysis.market_risk import (
    calculate_daily_returns,
    calculate_volatility,
    calculate_drawdown,
    calculate_ma_deviation,
    calculate_fx_change,
    normalize_percentile,
    calculate_weighted_score,
    classify_risk_level,
    calc_risk,
)


# 1. 일일 수익률
def test_daily_returns():
    close = pd.Series([100, 110, 99])
    result = calculate_daily_returns(close)

    assert pd.isna(result.iloc[0])
    assert result.iloc[1] == pytest.approx(0.1)
    assert result.iloc[2] == pytest.approx(-0.1)


# 2. 연율화 변동성
def test_volatility():
    close = pd.Series([100, 110, 99, 108.9])
    result = calculate_volatility(close, window=3)

    expected = np.std(
        [0.1, -0.1, 0.1], ddof=1
    ) * np.sqrt(252)

    assert result.iloc[:3].isna().all()
    assert result.iloc[3] == pytest.approx(expected)


def test_volatility_constant_price():
    close = pd.Series([100.0] * 30)
    result = calculate_volatility(close)

    assert result.iloc[-1] == pytest.approx(0.0)


# 3. 고점 대비 하락률
def test_drawdown():
    close = pd.Series([100, 120, 110, 90, 120, 100])
    result = calculate_drawdown(close, window=3)

    assert result.iloc[:2].isna().all()
    assert result.iloc[2] == pytest.approx(-0.0833333333)
    assert result.iloc[3] == pytest.approx(-0.25)
    assert result.iloc[4] == pytest.approx(0.0)


# 4. 이동평균 이격도
def test_ma_deviation():
    close = pd.Series([100, 120, 110, 90])
    result = calculate_ma_deviation(close, window=3)

    assert result.iloc[:2].isna().all()
    assert result.iloc[2] == pytest.approx(0.0)
    assert result.iloc[3] == pytest.approx(-0.15625)


# 5. 환율 상승률
def test_fx_change():
    fx = pd.Series([1300, 1320, 1350, 1365])
    result = calculate_fx_change(fx, window=3)

    assert result.iloc[:3].isna().all()
    assert result.iloc[3] == pytest.approx(0.05)


# 6. 백분위 정규화
def test_normalize_percentile():
    series = pd.Series([10, 20, 30, 40, 50, 20, 10])
    result = normalize_percentile(series, window=5)

    assert result.iloc[:4].isna().all()
    assert result.iloc[4] == pytest.approx(100)
    assert result.iloc[5] == pytest.approx(12.5)
    assert result.iloc[6] == pytest.approx(0)


def test_normalize_percentile_reverse():
    series = pd.Series([10, 20, 30, 40, 50, 20, 10])
    result = normalize_percentile(
        series, window=5, reverse=True
    )

    assert result.iloc[4] == pytest.approx(0)
    assert result.iloc[5] == pytest.approx(87.5)
    assert result.iloc[6] == pytest.approx(100)


def test_normalize_percentile_ties():
    series = pd.Series([10, 10, 10, 10, 10])
    result = normalize_percentile(series, window=5)

    assert result.iloc[-1] == pytest.approx(50)


def test_normalize_percentile_missing():
    series = pd.Series([10, 20, np.nan, 40, 50])
    result = normalize_percentile(series, window=5)

    assert result.isna().all()


# 7. 가중합
def test_weighted_score():
    result = calculate_weighted_score(
        pd.Series([85]),
        pd.Series([70]),
        pd.Series([60]),
        pd.Series([40]),
    )

    assert result.iloc[0] == pytest.approx(68.75)


@pytest.mark.parametrize("score", [0, 50, 100])
def test_weighted_score_equal_inputs(score):
    series = pd.Series([score])

    result = calculate_weighted_score(
        series, series, series, series
    )

    assert result.iloc[0] == pytest.approx(score)


def test_weighted_score_missing():
    result = calculate_weighted_score(
        pd.Series([85]),
        pd.Series([np.nan]),
        pd.Series([60]),
        pd.Series([40]),
    )

    assert pd.isna(result.iloc[0])


# 8. 위험도 등급 분류
@pytest.mark.parametrize(
    "score, expected",
    [
        (0, "안전"),
        (24.99, "안전"),
        (nextafter(25, -inf), "보통"),
        (25, "보통"),
        (49.99, "보통"),
        (nextafter(50, -inf), "주의"),
        (50, "주의"),
        (68.75, "주의"),
        (74.99, "주의"),
        (nextafter(75, -inf), "위험"),
        (75, "위험"),
        (100, "위험"),
        (np.nan, None),
    ],
)
def test_classify_risk_level(score, expected):
    assert classify_risk_level(score) == expected


@pytest.mark.parametrize("score", [-1, 101])
def test_classify_invalid_score(score):
    with pytest.raises(ValueError):
        classify_risk_level(score)


# 9. 통합 테스트용 데이터
@pytest.fixture
def market_data():
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2022-01-03", periods=800)

    close = pd.Series(
        2500 * np.cumprod(
            1 + rng.normal(0, 0.01, 800)
        ),
        index=dates,
    )

    fx = pd.Series(
        1300 * np.cumprod(
            1 + rng.normal(0, 0.003, 800)
        ),
        index=dates,
    )

    return close, fx


# 10. 통합 함수
def test_calc_risk(market_data):
    close, fx = market_data
    result = calc_risk(close, fx)

    expected_columns = {
        "close",
        "exchange_rate",
        "volatility",
        "drawdown",
        "ma_deviation",
        "fx_change",
        "volatility_score",
        "drawdown_score",
        "ma_deviation_score",
        "fx_change_score",
        "score",
        "level",
    }

    assert len(result) == 800
    assert set(result.columns) == expected_columns
    assert result["score"].notna().sum() == 298

    valid = result["score"].dropna()
    assert valid.between(0, 100).all()

    for score, level in zip(
        result["score"], result["level"]
    ):
        if pd.isna(score):
            assert pd.isna(level)
        else:
            assert level == classify_risk_level(score)


def test_calc_risk_insufficient_data():
    close = pd.Series([100.0] * 100)
    fx = pd.Series([1300.0] * 100)

    result = calc_risk(close, fx)

    assert result["score"].isna().all()
    assert result["level"].isna().all()


def test_calc_risk_date_alignment(market_data):
    close, fx = market_data

    result = calc_risk(
        close.iloc[::-1],
        fx.iloc[10:],
    )

    assert result.index.is_monotonic_increasing
    assert result.index.equals(close.index[10:])


# 11. 미래 데이터 참조 방지
def test_no_future_data_leakage(market_data):
    close, fx = market_data

    full = calc_risk(close, fx)
    partial = calc_risk(
        close.iloc[:600],
        fx.iloc[:600],
    )

    pd.testing.assert_frame_equal(
        full.iloc[:600],
        partial,
    )
