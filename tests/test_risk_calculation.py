from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine

from backend.analysis.asset_risk import score_assets
from backend.analysis.market_risk import calc_risk
from backend.services.risk_calculation import calculate_risk_snapshot


@pytest.fixture
def connection():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE assets (
                    ticker TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
                    symbol TEXT, market TEXT, unit TEXT
                )
            """)
            # Allow legacy rows that violate the production date and primary-key constraints.
            connection.exec_driver_sql("""
                CREATE TABLE market_daily (ticker TEXT, date TEXT, close)
            """)
            yield connection
    finally:
        engine.dispose()


def add_assets(connection, assets):
    connection.exec_driver_sql(
        "INSERT INTO assets (ticker, name, type) VALUES (?, ?, ?)", assets,
    )


def add_prices(connection, ticker, series):
    connection.exec_driver_sql(
        "INSERT INTO market_daily (ticker, date, close) VALUES (?, ?, ?)",
        [(ticker, day.date().isoformat(), float(close)) for day, close in series.items()],
    )


def price_series(dates, rng):
    return pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, len(dates))), index=dates)


def test_market_snapshot_uses_common_observations_at_or_before_cutoff(connection):
    add_assets(connection, [("KS11", "KOSPI", "index"), ("USD/KRW", "FX", "index")])
    dates = pd.bdate_range("2023-01-02", periods=515)
    cutoff = dates[-3]
    rng = np.random.default_rng(11)
    kospi = price_series(dates.delete(7), rng)
    fx = price_series(dates.delete(5), rng)
    add_prices(connection, "KS11", kospi.iloc[::-1])
    add_prices(connection, "USD/KRW", fx.iloc[::-1])

    result = calculate_risk_snapshot(connection, cutoff.date())

    assert result.as_of_date == cutoff.date()
    assert result.market.index.is_monotonic_increasing
    assert result.market.index.max() == cutoff
    assert result.market["score"].notna().any()
    expected = calc_risk(kospi.loc[:cutoff], fx.loc[:cutoff]).rename_axis("date")
    expected["ticker"] = "KS11"
    pd.testing.assert_frame_equal(result.market, expected, check_like=True)


def test_price_cleanup_discards_invalid_and_conflicting_rows(connection):
    add_assets(connection, [("KS11", "KOSPI", "index"), ("USD/KRW", "FX", "index")])
    day_strings = [f"2024-01-{day:02}" for day in range(1, 13)]
    kospi_rows = [
        (day_strings[8], 110),
        (day_strings[4], 0),
        (day_strings[0], "100.0"),
        (day_strings[1], 101.0),
        (day_strings[6], None),
        (day_strings[2], 102.0),
        (day_strings[0], 100.0),
        (day_strings[2], 999.0),
        (day_strings[3], -1),
        (day_strings[7], float("inf")),
        (day_strings[5], "no-price"),
        (day_strings[9], "NaN"),
        (day_strings[1], "bad duplicate"),
        ("0000-00-00", 10000.0),
        (None, 10000.0),
        (day_strings[10], 10000.0),
    ]
    connection.exec_driver_sql(
        "INSERT INTO market_daily VALUES (?, ?, ?)",
        [("KS11", day, close) for day, close in kospi_rows]
        + [("USD/KRW", day, 1200.0) for day in day_strings]
        + [("USD/KRW", "0000-00-00", 1200.0)],
    )

    market = calculate_risk_snapshot(connection, date(2024, 1, 10)).market

    assert market.index.strftime("%Y-%m-%d").tolist() == [day_strings[i] for i in (0, 1, 8)]
    assert market["close"].tolist() == [100.0, 101.0, 110.0]
    assert market["score"].isna().all()


def test_asset_snapshot_is_same_day_per_type_and_keeps_all_scores(connection):
    universe = [
        (f"{kind}{index:02}", f"{kind} {index}", kind)
        for kind in ("etf", "stock")
        for index in range(12)
    ]
    universe.append(("no-cutoff", "No cutoff price", "stock"))
    add_assets(connection, universe)
    dates = pd.bdate_range("2024-01-02", periods=255)
    cutoff = dates[-2]
    rng = np.random.default_rng(19)
    prices = {ticker: price_series(dates, rng) for ticker, _, _ in universe}
    prices["no-cutoff"] = prices["no-cutoff"].drop(cutoff)
    for ticker, series in prices.items():
        add_prices(connection, ticker, series.iloc[::-1])

    result = calculate_risk_snapshot(connection, cutoff.date())

    assert result.market.empty
    assets = pd.DataFrame(universe, columns=["ticker", "name", "type"])
    cutoff_prices = {ticker: series.loc[:cutoff] for ticker, series in prices.items()}
    for kind, frame in (("etf", result.etf), ("stock", result.stock)):
        assert len(frame) == 12
        assert frame["date"].eq(cutoff).all()
        assert frame["type"].eq(kind).all()
        assert frame["score"].between(0, 100).all()
        assert "rank" not in frame
        expected = score_assets(cutoff_prices, assets, pd.Timestamp(cutoff.date()), kind)
        pd.testing.assert_frame_equal(
            frame.sort_values("ticker").reset_index(drop=True),
            expected.sort_values("ticker").reset_index(drop=True),
        )


def test_asset_snapshot_keeps_unscored_singleton_and_excludes_short_history(connection):
    add_assets(connection, [("single", "Single ETF", "etf"), ("short", "Short stock", "stock")])
    dates = pd.bdate_range("2024-01-02", periods=252)
    rng = np.random.default_rng(29)
    add_prices(connection, "single", price_series(dates, rng))
    add_prices(connection, "short", price_series(dates[1:], rng))

    result = calculate_risk_snapshot(connection, dates[-1].date())

    assert result.etf["ticker"].tolist() == ["single"]
    assert result.etf["score"].isna().all()
    assert result.etf["level"].isna().all()
    assert result.stock.empty


def test_empty_database_returns_frames_with_writer_columns(connection):
    result = calculate_risk_snapshot(connection, date(2024, 1, 2))

    assert result.market.empty
    assert isinstance(result.market.index, pd.DatetimeIndex)
    assert result.market.index.name == "date"
    assert {"ticker", "fx_change_score", "score", "level"} <= set(result.market.columns)
    for frame in (result.etf, result.stock):
        assert frame.empty
        assert {
            "ticker", "date", "volatility_score", "drawdown_score",
            "ma_deviation_score", "score", "level",
        } <= set(frame.columns)
