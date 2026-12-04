import os
from datetime import date, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from backend.services.risk_calculation import calculate_risk_snapshot


@pytest.fixture
def mysql_connection():
    raw_url = os.environ.get("RISK_TEST_MYSQL_URL")
    if not raw_url:
        pytest.skip("set RISK_TEST_MYSQL_URL to run the MySQL integration test")

    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        pytest.fail("RISK_TEST_MYSQL_URL is not a valid SQLAlchemy URL", pytrace=False)
    if url.get_backend_name() != "mysql":
        pytest.fail("RISK_TEST_MYSQL_URL must use the mysql dialect", pytrace=False)

    try:
        engine = create_engine(url, poolclass=NullPool)
    except (ImportError, SQLAlchemyError, ValueError):
        pytest.fail("unable to create the MySQL test engine; use mysql+pymysql", pytrace=False)
    try:
        try:
            connection = engine.connect()
        except SQLAlchemyError:
            pytest.fail("unable to connect using RISK_TEST_MYSQL_URL", pytrace=False)
        with connection:
            yield connection
    finally:
        engine.dispose()


def test_calculate_snapshot_with_mysql(mysql_connection):
    # Session-local tables shadow production names and vanish when the connection closes.
    mysql_connection.exec_driver_sql("""
        CREATE TEMPORARY TABLE assets (
            ticker VARCHAR(20) PRIMARY KEY,
            symbol VARCHAR(10) UNIQUE,
            name VARCHAR(50) NOT NULL,
            type ENUM('index', 'etf', 'stock') NOT NULL,
            market VARCHAR(10) NOT NULL,
            unit VARCHAR(10) NOT NULL
        )
    """)
    mysql_connection.exec_driver_sql("""
        CREATE TEMPORARY TABLE market_daily (
            ticker VARCHAR(20) NOT NULL,
            date DATE NOT NULL,
            close DOUBLE NOT NULL,
            PRIMARY KEY (ticker, date)
        )
    """)
    etf_tickers = [f"E{index:02}" for index in range(11)]
    stock_tickers = ["S01", "S02", "S03"]
    assets = [
        {"ticker": "KS11", "symbol": "kospi", "type": "index", "market": "KOSPI", "unit": "point"},
        {"ticker": "USD/KRW", "symbol": "usdkrw", "type": "index", "market": "FX", "unit": "KRW"},
    ]
    for tickers, asset_type, market in (
        (etf_tickers, "etf", "KRX"),
        (stock_tickers, "stock", "KOSPI"),
    ):
        assets.extend(
            {"ticker": ticker, "symbol": None, "type": asset_type, "market": market, "unit": "KRW"}
            for ticker in tickers
        )
    mysql_connection.execute(text("""
        INSERT INTO assets (ticker, symbol, name, type, market, unit)
        VALUES (:ticker, :symbol, :ticker, :type, :market, :unit)
    """), assets)

    dates = [date(2024, 1, 1) + timedelta(days=offset) for offset in range(506)]
    as_of_date, future = dates[-2:]
    missing_observations = {("USD/KRW", dates[0]), ("S03", as_of_date)}
    mysql_connection.execute(text("""
        INSERT INTO market_daily (ticker, date, close) VALUES (:ticker, :date, :close)
    """), [
        {
            "ticker": asset["ticker"],
            "date": day,
            "close": 100 + ordinal + offset * 0.1 + offset % (ordinal + 2),
        }
        for ordinal, asset in enumerate(assets)
        for offset, day in enumerate(dates)
        if (asset["ticker"], day) not in missing_observations
    ])

    snapshot = calculate_risk_snapshot(mysql_connection, as_of_date)

    assert snapshot.as_of_date == as_of_date
    assert snapshot.market.index.equals(pd.DatetimeIndex(dates[1:-1], name="date"))
    assert snapshot.market["ticker"].eq("KS11").all()
    assert snapshot.market["score"].dropna().between(0, 100).all()
    assert snapshot.market["score"].notna().sum() == 2
    for frame, tickers in ((snapshot.etf, etf_tickers), (snapshot.stock, stock_tickers[:2])):
        assert sorted(frame["ticker"]) == tickers
        assert pd.to_datetime(frame["date"]).eq(pd.Timestamp(as_of_date)).all()
        assert frame["score"].between(0, 100).all()
    assert pd.Timestamp(future) not in snapshot.market.index
