from datetime import date, timedelta
import sys
from types import ModuleType

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.mock.assets import MOCK_ASSETS
from backend.mock.market import MARKET_CONFIG, MOCK_MARKET_HISTORY
from backend.mock.ranking import MOCK_ASSET_RISKS
from backend.mock.risk import MOCK_DATE, MOCK_RISK_HISTORY, MOCK_RISK_TODAY
from backend.services.database import get_connection


client = TestClient(app)


@pytest.fixture
def database():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False},
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TABLE assets (
                ticker TEXT PRIMARY KEY, symbol TEXT UNIQUE, name TEXT,
                type TEXT, market TEXT, unit TEXT
            )
        """)
        connection.exec_driver_sql("""
            CREATE TABLE market_daily (
                ticker TEXT, date DATE, close REAL, PRIMARY KEY (ticker, date)
            )
        """)
        connection.exec_driver_sql("""
            CREATE TABLE risk_score (
                ticker TEXT, date DATE, volatility REAL, drawdown REAL, ma_gap REAL,
                fx REAL, score REAL, level TEXT, PRIMARY KEY (ticker, date)
            )
        """)
        symbols = {"KS11": "kospi", "IXIC": "nasdaq", "USD/KRW": "usdkrw", "VIX": "vix"}
        assets = [{**asset, "symbol": None, "unit": "KRW"}
                  for asset in MOCK_ASSETS if asset["type"] != "index"]
        assets.extend(
            {"ticker": ticker, "symbol": symbol, "type": "index", "market": market,
             "name": MARKET_CONFIG[symbol]["name"], "unit": MARKET_CONFIG[symbol]["unit"]}
            for (ticker, symbol), market in zip(symbols.items(), ("KOSPI", "NASDAQ", "FX", "CBOE"))
        )
        connection.execute(text("""
            INSERT INTO assets VALUES (:ticker, :symbol, :name, :type, :market, :unit)
        """), assets)
        connection.execute(text("""
            INSERT INTO market_daily VALUES (:ticker, :date, :value)
        """), [
            {"ticker": ticker, **point}
            for ticker, symbol in symbols.items() for point in MOCK_MARKET_HISTORY[symbol]
        ])
        empty_indicators = dict.fromkeys(("volatility", "drawdown", "ma_gap", "fx"))
        risk_rows = [
            {"ticker": "KS11", **empty_indicators, **point,
             **(MOCK_RISK_TODAY["indicators"] if point["date"] == MOCK_DATE else {})}
            for point in MOCK_RISK_HISTORY
        ]
        risk_rows.extend(
            {**asset, "date": MOCK_DATE, "fx": None, **asset["indicators"]}
            for asset in MOCK_ASSET_RISKS
        )
        connection.execute(text("""
            INSERT INTO risk_score
            VALUES (:ticker, :date, :volatility, :drawdown, :ma_gap, :fx, :score, :level)
        """), risk_rows)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def use_test_database(database):
    def connect():
        with database.connect() as connection:
            yield connection

    app.dependency_overrides[get_connection] = connect
    yield
    app.dependency_overrides.pop(get_connection)


def test_empty_risk_scores(database):
    with database.begin() as connection:
        connection.exec_driver_sql("DELETE FROM risk_score")

    response = client.get("/api/risk/today")
    assert response.status_code == 200
    assert response.json()["score"] is None
    assert response.json()["level"] is None
    assert client.get("/api/risk/history").json()["data"] == []
    assert client.get("/api/risk/ranking?type=etf").json()["data"] == []


def test_ranking_uses_one_snapshot_and_breaks_ties_by_ticker(database):
    with database.begin() as connection:
        connection.exec_driver_sql("UPDATE risk_score SET score = 55")
        older_ticker = connection.exec_driver_sql(
            "SELECT MIN(ticker) FROM assets WHERE type = 'etf'"
        ).scalar_one()
        connection.execute(text("""
            UPDATE risk_score SET date = :older_date WHERE ticker = :ticker
        """), {"older_date": MOCK_DATE - timedelta(days=1), "ticker": older_ticker})

    body = client.get("/api/risk/ranking?type=etf&order=desc&limit=5").json()
    tickers = [item["ticker"] for item in body["data"]]
    assert body["date"] == MOCK_DATE.isoformat()
    assert body["universe_size"] == 9
    assert body["count"] == 5
    assert tickers == sorted(tickers)
    assert older_ticker not in tickers
    assert all(item["reason"] for item in body["data"])


def test_market_endpoints_ignore_invalid_prices_and_keep_empty_indicator(database):
    with database.begin() as connection:
        connection.execute(text("""
            INSERT INTO market_daily VALUES ('KS11', :date, 0)
        """), {"date": MOCK_DATE + timedelta(days=1)})
        connection.exec_driver_sql("DELETE FROM market_daily WHERE ticker = 'IXIC'")

    market = client.get("/api/market/today").json()["data"]
    kospi = next(item for item in market if item["symbol"] == "kospi")
    nasdaq = next(item for item in market if item["symbol"] == "nasdaq")
    history = client.get("/api/market/history?symbol=kospi&days=1").json()
    assert kospi["date"] == history["end_date"] == MOCK_DATE.isoformat()
    assert history["data"] == [{"date": kospi["date"], "value": kospi["value"]}]
    assert nasdaq["value"] is nasdaq["change"] is nasdaq["change_rate"] is None
    assert client.get("/api/market/history?symbol=nasdaq").json()["data"] == []


def test_risk_endpoints_ignore_out_of_range_scores_and_match_levels(database):
    with database.begin() as connection:
        connection.execute(text("""
            INSERT INTO risk_score (ticker,date,score,level)
            VALUES ('KS11',:date,101,'위험'), ('069500',:date,-1,'안전')
        """), {"date": MOCK_DATE + timedelta(days=1)})
        connection.execute(text("""
            UPDATE risk_score SET score=75, level='주의', ma_gap=101
            WHERE ticker IN ('KS11', '069500') AND date=:date
        """), {"date": MOCK_DATE})

    latest = client.get("/api/risk/today").json()
    history = client.get("/api/risk/history?days=1").json()
    ranking = client.get("/api/risk/ranking?type=etf&order=desc").json()
    assert latest["date"] == history["end_date"] == ranking["date"] == MOCK_DATE.isoformat()
    assert latest["level"] == "위험" and latest["indicators"]["ma_gap"] is None
    assert history["data"] == [{"date": latest["date"], "score": 75, "level": "위험"}]
    etf = next(item for item in ranking["data"] if item["ticker"] == "069500")
    assert etf["level"] == "위험" and etf["indicators"]["ma_gap"] is None
    assert ranking["count"] == 10


@pytest.mark.parametrize("bad_url", [True, False])
def test_database_failures_return_503_without_connection_details(monkeypatch, bad_url):
    db = ModuleType("db.connection")
    engine = create_engine("sqlite://")

    def invalid_engine(name):
        if name == "engine":
            raise ArgumentError("sensitive configuration")
        raise AttributeError(name)

    if bad_url:
        db.__getattr__ = invalid_engine
        expected = "Database is not configured"
    else:
        db.engine = engine
        expected = "Database is unavailable"

    try:
        with monkeypatch.context() as patch:
            patch.setitem(sys.modules, "db.connection", db)
            patch.delitem(app.dependency_overrides, get_connection)
            response = client.get("/api/assets")
            assert response.status_code == 503
            assert response.json() == {"detail": expected}
            assert client.get("/health").status_code == 200
    finally:
        engine.dispose()


# 1. 기본 서버 테스트

def test_root():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["message"] == "Market Risk Monitor API"


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# 2. 자산 목록 API 테스트

def test_assets_all():
    response = client.get("/api/assets")
    assert response.status_code == 200

    body = response.json()

    assert body["count"] == 24
    assert len(body["data"]) == 24


@pytest.mark.parametrize(
    "asset_type, expected_count",
    [
        ("stock", 10),
        ("etf", 10),
        ("index", 4),
    ],
)
def test_assets_filter(asset_type, expected_count):
    response = client.get(
        "/api/assets",
        params={"type": asset_type},
    )

    assert response.status_code == 200

    body = response.json()

    assert body["count"] == expected_count
    assert len(body["data"]) == expected_count
    assert all(
        item["type"] == asset_type
        for item in body["data"]
    )


def test_assets_invalid_type():
    response = client.get(
        "/api/assets",
        params={"type": "invalid"},
    )

    assert response.status_code == 422


# 3. 시장 위험도 API 테스트

def test_risk_today():
    response = client.get("/api/risk/today")
    assert response.status_code == 200

    body = response.json()

    assert body["score"] == 68.75
    assert body["level"] == "주의"
    assert 0 <= body["score"] <= 100

    calculated_score = sum(
        body["indicators"][key] * weight
        for key, weight in body["weights"].items()
    )

    assert sum(body["weights"].values()) == pytest.approx(1.0)
    assert body["score"] == pytest.approx(calculated_score)


@pytest.mark.parametrize("days", [1, 30, 90, 365, 1095])
def test_risk_history(days):
    response = client.get(
        "/api/risk/history",
        params={"days": days},
    )

    assert response.status_code == 200

    body = response.json()
    data = body["data"]

    assert body["days"] == days
    assert body["count"] == len(data)
    assert 0 < len(data) <= days

    dates = [
        date.fromisoformat(item["date"])
        for item in data
    ]

    end_date = date.fromisoformat(body["end_date"])
    start_date = end_date - timedelta(days=days - 1)

    assert dates == sorted(set(dates))
    assert all(start_date <= d <= end_date for d in dates)
    assert all(d.weekday() < 5 for d in dates)

    for item in data:
        score = item["score"]

        assert 0 <= score <= 100

        if score >= 75:
            expected_level = "위험"
        elif score >= 50:
            expected_level = "주의"
        elif score >= 25:
            expected_level = "보통"
        else:
            expected_level = "안전"

        assert item["level"] == expected_level


@pytest.mark.parametrize("days", [0, -1, 1096, "abc"])
def test_risk_history_invalid_days(days):
    response = client.get(
        "/api/risk/history",
        params={"days": days},
    )

    assert response.status_code == 422


def test_risk_today_history_consistency():
    today = client.get("/api/risk/today").json()
    history = client.get("/api/risk/history").json()

    latest = history["data"][-1]

    assert today["date"] == latest["date"]
    assert today["score"] == latest["score"]
    assert today["level"] == latest["level"]


# 4. 종목 위험도 순위 API 테스트

@pytest.mark.parametrize(
    "asset_type, order",
    [
        ("etf", "asc"),
        ("etf", "desc"),
        ("stock", "asc"),
        ("stock", "desc"),
    ],
)
def test_ranking(asset_type, order):
    response = client.get(
        "/api/risk/ranking",
        params={
            "type": asset_type,
            "order": order,
            "limit": 10,
        },
    )

    assert response.status_code == 200

    body = response.json()
    data = body["data"]

    assert len(data) == 10
    assert body["count"] == 10
    assert body["universe_size"] == 10

    scores = [item["score"] for item in data]
    ranks = [item["rank"] for item in data]

    assert ranks == list(range(1, 11))
    assert all(0 <= score <= 100 for score in scores)

    assert scores == sorted(
        scores,
        reverse=(order == "desc"),
    )


@pytest.mark.parametrize(("asset_type", "order"), [("etf", "asc"), ("stock", "desc")])
def test_ranking_default_order_depends_on_asset_type(asset_type, order):
    response = client.get("/api/risk/ranking", params={"type": asset_type, "limit": 3})
    explicit = client.get(
        "/api/risk/ranking",
        params={"type": asset_type, "order": order, "limit": 3},
    )

    assert response.status_code == explicit.status_code == 200
    assert response.json()["order"] == order
    assert response.json() == explicit.json()


def test_ranking_openapi_documents_conditional_default():
    endpoint = client.get("/openapi.json").json()["paths"]["/api/risk/ranking"]["get"]
    order = next(parameter for parameter in endpoint["parameters"] if parameter["name"] == "order")

    assert not order["required"]
    assert "default" not in order["schema"]
    assert "ETFs in ascending order (asc)" in order["description"]
    assert "stocks in descending order (desc)" in order["description"]


@pytest.mark.parametrize("limit", [1, 3, 5])
def test_ranking_limit(limit):
    response = client.get(
        "/api/risk/ranking",
        params={
            "type": "etf",
            "order": "asc",
            "limit": limit,
        },
    )

    assert response.status_code == 200
    assert len(response.json()["data"]) == limit


@pytest.mark.parametrize(
    "params",
    [
        {"type": "invalid"},
        {"type": "etf", "order": "invalid"},
        {"type": "etf", "limit": 0},
        {"type": "etf", "limit": 101},
        {},
    ],
)
def test_ranking_invalid_params(params):
    response = client.get(
        "/api/risk/ranking",
        params=params,
    )

    assert response.status_code == 422


# 5. 시장 정보 API 테스트

def test_market_today():
    response = client.get("/api/market/today")
    assert response.status_code == 200

    data = response.json()["data"]

    assert len(data) == 4

    symbols = {item["symbol"] for item in data}

    assert symbols == {
        "kospi", "nasdaq", "usdkrw", "vix"
    }


@pytest.mark.parametrize(
    "symbol",
    ["kospi", "nasdaq", "usdkrw", "vix"],
)
@pytest.mark.parametrize("days", [90, 1095])
def test_market_history(symbol, days):
    response = client.get(
        "/api/market/history",
        params={
            "symbol": symbol,
            "days": days,
        },
    )

    assert response.status_code == 200

    body = response.json()
    data = body["data"]

    assert body["symbol"] == symbol
    assert body["days"] == days
    assert body["count"] == len(data)
    assert 0 < len(data) <= days

    dates = [item["date"] for item in data]

    assert dates == sorted(set(dates))
    assert all(item["value"] > 0 for item in data)


@pytest.mark.parametrize(
    "params",
    [
        {"symbol": "invalid"},
        {"symbol": "kospi", "days": 0},
        {"symbol": "kospi", "days": 1096},
        {},
    ],
)
def test_market_invalid_params(params):
    response = client.get(
        "/api/market/history",
        params=params,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "symbol",
    ["kospi", "nasdaq", "usdkrw", "vix"],
)
def test_market_today_history_consistency(symbol):
    today = client.get("/api/market/today").json()

    history = client.get(
        "/api/market/history",
        params={"symbol": symbol, "days": 90},
    ).json()

    latest = history["data"][-1]
    previous = history["data"][-2]

    item = next(
        item for item in today["data"]
        if item["symbol"] == symbol
    )

    assert item["date"] == latest["date"]
    assert item["value"] == latest["value"]

    change = latest["value"] - previous["value"]
    change_rate = change / previous["value"] * 100

    assert item["change"] == pytest.approx(
        round(change, 2)
    )

    assert item["change_rate"] == pytest.approx(
        round(change_rate, 2)
    )


# 6. CORS 테스트

@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
)
def test_cors_allowed_origin(origin):
    response = client.get(
        "/health",
        headers={"Origin": origin},
    )

    assert response.status_code == 200

    assert response.headers[
        "access-control-allow-origin"
    ] == origin


def test_cors_disallowed_origin():
    response = client.get(
        "/health",
        headers={"Origin": "http://example.com"},
    )

    assert "access-control-allow-origin" not in response.headers


def test_cors_preflight():
    response = client.options(
        "/api/assets",
        headers={
            "Origin": "http://localhost:5500",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200

    assert response.headers[
        "access-control-allow-origin"
    ] == "http://localhost:5500"
