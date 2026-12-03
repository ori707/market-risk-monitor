from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Date, text
from sqlalchemy.engine import Connection

from backend.analysis.asset_risk import ASSET_RISK_WEIGHTS
from backend.analysis.market_risk import classify_risk_level

MARKET_TICKER = "KS11"
MARKET_SYMBOLS = ("kospi", "nasdaq", "usdkrw", "vix")
INDICATORS = ("volatility", "drawdown", "ma_gap", "fx")


def rows(connection: Connection, sql: str, **params) -> list[dict]:
    return [dict(row) for row in connection.execute(
        text(sql).columns(date=Date()), params
    ).mappings()]


def today():
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def history_window(end_date, days: int) -> dict:
    end_date = end_date or today()
    return {
        "days": days,
        "start_date": end_date - timedelta(days=days - 1),
        "end_date": end_date,
    }


def list_assets(connection: Connection, asset_type: str) -> list[dict]:
    return rows(connection, """
        SELECT ticker, name, type, market FROM assets
        WHERE (:asset_type = 'all' OR type = :asset_type)
        ORDER BY ticker
    """, asset_type=asset_type)


def market_assets(connection: Connection) -> dict:
    return {row["symbol"]: row for row in rows(connection, """
        SELECT ticker, symbol, name, unit FROM assets WHERE type = 'index'
    """)}


def market_today(connection: Connection) -> list[dict]:
    assets = market_assets(connection)
    data = []
    for symbol in MARKET_SYMBOLS:
        if symbol not in assets:
            continue
        asset = assets[symbol]
        latest = rows(connection, """
            SELECT date, close AS value FROM market_daily
            WHERE ticker = :ticker AND close > 0 ORDER BY date DESC LIMIT 2
        """, ticker=asset["ticker"])
        current = latest[0] if latest else {"date": today(), "value": None}
        change = change_rate = None
        if len(latest) == 2:
            previous = latest[1]["value"]
            difference = current["value"] - previous
            change = round(difference, 2)
            if previous:
                change_rate = round(difference / previous * 100, 2)
        data.append({
            **asset, **current, "change": change, "change_rate": change_rate,
        })
    return data


def market_history(connection: Connection, asset: dict, days: int) -> dict:
    ticker = asset["ticker"]
    latest, = rows(connection, """
        SELECT MAX(date) AS date FROM market_daily WHERE ticker = :ticker AND close > 0
    """, ticker=ticker)
    window = history_window(latest["date"], days)
    data = rows(connection, """
        SELECT date, close AS value FROM market_daily
        WHERE ticker = :ticker AND close > 0 AND date BETWEEN :start_date AND :end_date
        ORDER BY date
    """, ticker=ticker, **window)
    return {**asset, **window, "count": len(data), "data": data}


def latest_market_risk(connection: Connection) -> dict:
    latest = rows(connection, """
        SELECT date, score, volatility, drawdown, ma_gap, fx
        FROM risk_score WHERE ticker = :ticker AND score BETWEEN 0 AND 100
        ORDER BY date DESC LIMIT 1
    """, ticker=MARKET_TICKER)
    return latest[0] if latest else {}


def risk_history(connection: Connection, days: int) -> dict:
    latest, = rows(connection, """
        SELECT MAX(date) AS date FROM risk_score
        WHERE ticker = :ticker AND score BETWEEN 0 AND 100
    """, ticker=MARKET_TICKER)
    window = history_window(latest["date"], days)
    data = rows(connection, """
        SELECT date, score FROM risk_score
        WHERE ticker = :ticker AND score BETWEEN 0 AND 100
          AND date BETWEEN :start_date AND :end_date
        ORDER BY date
    """, ticker=MARKET_TICKER, **window)
    return {
        **window,
        "count": len(data),
        "data": [{**row, "level": classify_risk_level(row["score"])} for row in data],
    }


def risk_indicators(row: dict, keys: tuple[str, ...] = INDICATORS) -> dict:
    indicators = {}
    for key in keys:
        score = row.get(key)
        indicators[key] = score if score is not None and 0 <= score <= 100 else None
    return indicators


def ranking_reason(indicators: dict) -> str:
    labels = {"volatility": "변동성", "drawdown": "낙폭", "ma_gap": "이동평균 이격도"}
    weights = {**ASSET_RISK_WEIGHTS, "ma_gap": ASSET_RISK_WEIGHTS["ma_deviation"]}
    contributions = {
        key: score * weights[key] for key, score in indicators.items() if score is not None
    }
    if not contributions:
        return "지표별 위험도 점수 미산출"
    key = max(contributions, key=contributions.__getitem__)
    return f"{labels[key]}의 위험도 기여가 가장 큼 (지표 점수 {indicators[key]:.2f}점)"


def ranking(connection: Connection, asset_type: str, order: str, limit: int) -> dict:
    latest, = rows(connection, """
        SELECT MAX(r.date) AS date
        FROM risk_score r JOIN assets a ON a.ticker = r.ticker
        WHERE a.type = :asset_type AND r.score BETWEEN 0 AND 100
    """, asset_type=asset_type)
    snapshot = rows(connection, """
        SELECT r.date, a.ticker, a.name, a.type, a.market, r.score,
               r.volatility, r.drawdown, r.ma_gap
        FROM risk_score r JOIN assets a ON a.ticker = r.ticker
        WHERE a.type = :asset_type AND r.date = :snapshot_date AND r.score BETWEEN 0 AND 100
    """, asset_type=asset_type, snapshot_date=latest["date"])
    snapshot.sort(key=lambda row: (
        -row["score"] if order == "desc" else row["score"], row["ticker"],
    ))
    data = []
    for rank, row in enumerate(snapshot[:limit], start=1):
        indicators = risk_indicators(row, ("volatility", "drawdown", "ma_gap"))
        data.append({
            **row,
            "rank": rank,
            "level": classify_risk_level(row["score"]),
            "indicators": indicators,
            "reason": ranking_reason(indicators),
        })
    return {
        "date": latest["date"] or today(),
        "type": asset_type,
        "order": order,
        "limit": limit,
        "universe_size": len(snapshot),
        "count": len(data),
        "data": data,
    }
