import numpy as np
import pandas as pd
import pytest

from backend.analysis.asset_risk import (
    calculate_asset_indicators,
    extract_asset_snapshot,
    normalize_cross_section,
    calculate_asset_weighted_score,
    score_asset_group,
    rank_assets,
    calc_asset_risk,
)

from backend.analysis.asset_risk import (
    calculate_asset_indicators,
    extract_asset_snapshot,
    normalize_cross_section,
    calculate_asset_weighted_score,
    score_asset_group,
    rank_assets,
    score_assets,
    calc_asset_risk,
)

@pytest.fixture
def sample_data():
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2025-01-01", periods=300)

    assets = pd.DataFrame({
        "ticker": ["A", "B", "C", "D", "E", "F"],
        "name": [
            "ETF A", "ETF B", "ETF C",
            "Stock D", "Stock E", "Stock F",
        ],
        "type": ["etf", "etf", "etf", "stock", "stock", "stock"],
    })

    prices = {
        ticker: pd.Series(
            100 * np.cumprod(
                1 + rng.normal(0, 0.005 * (i + 1), 300)
            ),
            index=dates,
        )
        for i, ticker in enumerate(assets["ticker"])
    }

    return prices, assets, dates


# 1. 원시 지표 계산

def test_calculate_asset_indicators(sample_data):
    prices, _, _ = sample_data

    result = calculate_asset_indicators(prices["A"])

    assert list(result.columns) == [
        "volatility", "drawdown", "ma_deviation"
    ]
    assert len(result) == 300
    assert result["volatility"].notna().sum() == 280
    assert result["drawdown"].notna().sum() == 49
    assert result["ma_deviation"].notna().sum() == 181


# 2. 기준일 지표 추출

def test_extract_asset_snapshot(sample_data):
    prices, _, dates = sample_data

    result = extract_asset_snapshot(prices["A"], dates[-1])

    assert result is not None
    assert set(result) == {
        "volatility", "drawdown", "ma_deviation"
    }
    assert all(np.isfinite(v) for v in result.values())


def test_snapshot_insufficient_data(sample_data):
    prices, _, dates = sample_data

    assert extract_asset_snapshot(
        prices["A"], dates[100]
    ) is None


def test_snapshot_missing_date(sample_data):
    prices, _, dates = sample_data

    assert extract_asset_snapshot(
        prices["A"], dates[-1] + pd.Timedelta(days=10)
    ) is None


def test_snapshot_no_future_data_leakage(sample_data):
    prices, _, dates = sample_data

    close = prices["A"]
    as_of_date = dates[260]

    original = extract_asset_snapshot(close, as_of_date)

    modified = close.copy()
    modified.loc[modified.index > as_of_date] *= 10

    changed = extract_asset_snapshot(modified, as_of_date)

    assert original == changed


# 3. 횡단면 정규화

def test_normalize_cross_section():
    values = pd.Series([10, 20, 30, 40, 50])

    result = normalize_cross_section(values)

    np.testing.assert_allclose(
        result, [0, 25, 50, 75, 100]
    )


def test_normalize_cross_section_reverse():
    values = pd.Series([10, 20, 30, 40, 50])

    result = normalize_cross_section(values, reverse=True)

    np.testing.assert_allclose(
        result, [100, 75, 50, 25, 0]
    )


def test_normalize_cross_section_ties():
    values = pd.Series([10, 20, 20, 40])

    result = normalize_cross_section(values)

    np.testing.assert_allclose(
        result, [0, 50, 50, 100]
    )


def test_normalize_cross_section_equal():
    values = pd.Series([10, 10, 10])

    result = normalize_cross_section(values)

    np.testing.assert_allclose(result, [50, 50, 50])


def test_normalize_cross_section_missing():
    values = pd.Series([10, 20, 30, np.nan])

    result = normalize_cross_section(values)

    np.testing.assert_allclose(
        result, [0, 50, 100, np.nan],
        equal_nan=True,
    )


def test_normalize_cross_section_infinite():
    values = pd.Series([10, 20, np.inf, -np.inf])

    result = normalize_cross_section(values)

    np.testing.assert_allclose(
        result, [0, 100, np.nan, np.nan],
        equal_nan=True,
    )


@pytest.mark.parametrize("values", [
    [10],
    [10, np.nan],
    [np.nan, np.nan],
    [],
])
def test_normalize_insufficient_assets(values):
    result = normalize_cross_section(
        pd.Series(values, dtype=float)
    )

    assert result.isna().all()


# 4. 가중합

def test_asset_weighted_score():
    result = calculate_asset_weighted_score(
        pd.Series([80]),
        pd.Series([60]),
        pd.Series([40]),
    )

    assert result.iloc[0] == pytest.approx(63.0)


@pytest.mark.parametrize("score", [0, 50, 100])
def test_asset_weighted_score_equal(score):
    result = calculate_asset_weighted_score(
        pd.Series([score]),
        pd.Series([score]),
        pd.Series([score]),
    )

    assert result.iloc[0] == pytest.approx(score)


def test_asset_weighted_score_missing():
    result = calculate_asset_weighted_score(
        pd.Series([80]),
        pd.Series([np.nan]),
        pd.Series([40]),
    )

    assert pd.isna(result.iloc[0])


# 5. 그룹 위험도 계산

def test_score_asset_group():
    df = pd.DataFrame({
        "ticker": ["A", "B", "C"],
        "volatility": [0.1, 0.2, 0.3],
        "drawdown": [-0.05, -0.15, -0.3],
        "ma_deviation": [0.1, 0.0, -0.1],
    })

    result = score_asset_group(df)

    np.testing.assert_allclose(
        result["score"], [0, 50, 100]
    )

    assert result["level"].tolist() == [
        "안전", "주의", "위험"
    ]


def test_score_asset_group_missing():
    df = pd.DataFrame({
        "ticker": ["A", "B", "C"],
        "volatility": [0.1, np.nan, 0.3],
        "drawdown": [-0.05, -0.15, -0.3],
        "ma_deviation": [0.1, 0.0, -0.1],
    })

    result = score_asset_group(df)

    assert result["ticker"].tolist() == ["A", "C"]


# 6. 순위 계산

@pytest.mark.parametrize("order, expected", [
    ("asc", ["D", "B", "C"]),
    ("desc", ["A", "C", "B"]),
])
def test_rank_assets(order, expected):
    df = pd.DataFrame({
        "ticker": ["A", "B", "C", "D"],
        "score": [80, 20, 50, 10],
    })

    result = rank_assets(df, order=order, limit=3)

    assert result["ticker"].tolist() == expected
    assert result["rank"].tolist() == [1, 2, 3]


def test_rank_assets_ties():
    df = pd.DataFrame({
        "ticker": ["C", "B", "A"],
        "score": [50, 50, 50],
    })

    result = rank_assets(df)

    assert result["ticker"].tolist() == ["A", "B", "C"]


def test_rank_assets_missing():
    df = pd.DataFrame({
        "ticker": ["A", "B", "C"],
        "score": [10, np.nan, 30],
    })

    result = rank_assets(df)

    assert result["ticker"].tolist() == ["A", "C"]


def test_rank_assets_invalid_order():
    df = pd.DataFrame({
        "ticker": ["A"],
        "score": [50],
    })

    with pytest.raises(ValueError):
        rank_assets(df, order="invalid")


def test_rank_assets_invalid_limit():
    df = pd.DataFrame({
        "ticker": ["A"],
        "score": [50],
    })

    with pytest.raises(ValueError):
        rank_assets(df, limit=0)


# 7. 통합 테스트

@pytest.mark.parametrize("asset_type, order, expected", [
    ("etf", "asc", {"A", "B", "C"}),
    ("stock", "desc", {"D", "E", "F"}),
])
def test_calc_asset_risk(
    sample_data, asset_type, order, expected
):
    prices, assets, dates = sample_data

    result = calc_asset_risk(
        prices, assets, dates[-1],
        asset_type, order,
    )

    assert set(result["ticker"]) == expected
    assert result["rank"].tolist() == [1, 2, 3]
    assert result["score"].between(0, 100).all()
    assert (result["type"] == asset_type).all()
    assert (result["date"] == dates[-1]).all()

    if order == "asc":
        assert result["score"].is_monotonic_increasing
    else:
        assert result["score"].is_monotonic_decreasing


def test_calc_asset_risk_limit(sample_data):
    prices, assets, dates = sample_data

    result = calc_asset_risk(
        prices, assets, dates[-1],
        "etf", "asc", limit=2,
    )

    assert len(result) == 2


def test_calc_asset_risk_missing_price(sample_data):
    prices, assets, dates = sample_data

    prices = prices.copy()
    del prices["A"]

    result = calc_asset_risk(
        prices, assets, dates[-1], "etf"
    )

    assert set(result["ticker"]) == {"B", "C"}


def test_calc_asset_risk_insufficient_data(sample_data):
    prices, assets, dates = sample_data

    result = calc_asset_risk(
        prices, assets, dates[100], "etf"
    )

    assert result.empty


def test_calc_asset_risk_single_asset(sample_data):
    prices, assets, dates = sample_data

    assets = assets.loc[assets["ticker"] == "A"]

    result = calc_asset_risk(
        prices, assets, dates[-1], "etf"
    )

    assert result.empty


@pytest.mark.parametrize("asset_type, order, limit", [
    ("index", "asc", 10),
    ("etf", "invalid", 10),
    ("etf", "asc", 0),
])
def test_calc_asset_risk_invalid_parameters(
    sample_data, asset_type, order, limit
):
    prices, assets, dates = sample_data

    with pytest.raises(ValueError):
        calc_asset_risk(
            prices, assets, dates[-1],
            asset_type, order, limit,
        )


def test_calc_asset_risk_group_independence(sample_data):
    prices, assets, dates = sample_data

    original = calc_asset_risk(
        prices, assets, dates[-1], "etf"
    )

    modified = prices.copy()
    modified["D"] = modified["D"] ** 2

    changed = calc_asset_risk(
        modified, assets, dates[-1], "etf"
    )

    pd.testing.assert_frame_equal(original, changed)

# 8. 전체 자산 위험도 점수 계산

def test_score_assets_returns_all_assets(sample_data):
    prices, _, dates = sample_data

    assets = pd.DataFrame({
        "ticker": [f"ETF{i:02d}" for i in range(15)],
        "name": [f"ETF {i}" for i in range(15)],
        "type": ["etf"] * 15,
    })

    expanded_prices = {
        ticker: prices["A"].copy()
        for ticker in assets["ticker"]
    }

    result = score_assets(
        expanded_prices, assets, dates[-1], "etf"
    )

    assert len(result) == 15
    assert set(result["ticker"]) == set(assets["ticker"])
    assert result["score"].between(0, 100).all()
    assert "rank" not in result.columns

    ranked = rank_assets(result, limit=10)

    assert len(ranked) == 10
    assert len(result) == 15


@pytest.mark.parametrize("asset_type, order", [
    ("etf", "asc"),
    ("stock", "desc"),
])
def test_score_assets_ranking_consistency(
    sample_data, asset_type, order
):
    prices, assets, dates = sample_data

    scored = score_assets(
        prices, assets, dates[-1], asset_type
    )

    expected = rank_assets(
        scored, order=order, limit=2
    )

    actual = calc_asset_risk(
        prices, assets, dates[-1],
        asset_type, order=order, limit=2,
    )

    pd.testing.assert_frame_equal(expected, actual)


def test_score_assets_empty(sample_data):
    prices, assets, dates = sample_data

    result = score_assets(
        prices, assets, dates[100], "etf"
    )

    assert result.empty
    assert "score" in result.columns
    assert "level" in result.columns


def test_score_assets_invalid_type(sample_data):
    prices, assets, dates = sample_data

    with pytest.raises(ValueError):
        score_assets(
            prices, assets, dates[-1], "index"
        )


def test_score_assets_single_asset(sample_data):
    prices, assets, dates = sample_data

    assets = assets.loc[assets["ticker"] == "A"]

    result = score_assets(
        prices, assets, dates[-1], "etf"
    )

    assert len(result) == 1
    assert result["score"].isna().all()
    assert rank_assets(result).empty


def test_score_assets_missing_price(sample_data):
    prices, assets, dates = sample_data

    prices = prices.copy()
    del prices["A"]

    result = score_assets(
        prices, assets, dates[-1], "etf"
    )

    assert set(result["ticker"]) == {"B", "C"}
    assert result["score"].notna().all()