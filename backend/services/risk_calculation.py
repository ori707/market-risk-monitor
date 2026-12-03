from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Connection

from backend.analysis.asset_risk import score_assets
from backend.analysis.market_risk import calc_risk

KOSPI_TICKER = "KS11"
FX_TICKER = "USD/KRW"


@dataclass(frozen=True)
class RiskCalculationResult:
    """기준일까지의 시장 시계열과 기준일의 유형별 전체 계산 결과."""

    as_of_date: date
    market: pd.DataFrame
    etf: pd.DataFrame
    stock: pd.DataFrame


def _clean_prices(raw: pd.DataFrame, cutoff: pd.Timestamp) -> dict[str, pd.Series]:
    prices = raw.assign(
        date=pd.to_datetime(raw["date"], errors="coerce", format="mixed").dt.normalize(),
        close=pd.to_numeric(raw["close"], errors="coerce"),
    )
    valid = (
        prices["date"].le(cutoff)
        & np.isfinite(prices["close"])
        & prices["close"].gt(0)
    )
    # 동일한 종가는 한 번만 사용하고, 서로 다른 유효 종가가 중복되면 그 날짜를 제외한다.
    prices = prices.loc[valid].drop_duplicates()
    prices = prices.drop_duplicates(subset=["ticker", "date"], keep=False).sort_values("date")
    return {
        ticker: group.set_index("date")["close"].astype(float)
        for ticker, group in prices.groupby("ticker", sort=False)
    }


def calculate_risk_snapshot(connection: Connection, as_of_date: date) -> RiskCalculationResult:
    """호출자가 제공한 연결로 가격을 조회하고 기존 위험도 모델을 실행한다."""
    cutoff = pd.Timestamp(as_of_date).normalize()
    assets = pd.read_sql(text("""
        SELECT ticker, name, type FROM assets
        WHERE type IN ('etf', 'stock')
        ORDER BY ticker
    """), connection)
    raw = pd.read_sql(text("""
        SELECT d.ticker, d.date, d.close
        FROM market_daily d JOIN assets a ON a.ticker = d.ticker
        WHERE d.date <= :cutoff
          AND (a.type IN ('etf', 'stock')
               OR (a.type = 'index' AND a.ticker IN (:kospi, :fx)))
    """), connection, params={"cutoff": cutoff.date(), "kospi": KOSPI_TICKER, "fx": FX_TICKER})
    prices = _clean_prices(raw, cutoff)

    empty_price = pd.Series(dtype=float, index=pd.DatetimeIndex([], name="date"))
    market = calc_risk(prices.get(KOSPI_TICKER, empty_price), prices.get(FX_TICKER, empty_price))
    market.insert(0, "ticker", KOSPI_TICKER)
    return RiskCalculationResult(
        as_of_date=cutoff.date(),
        market=market,
        etf=score_assets(prices, assets, cutoff, "etf"),
        stock=score_assets(prices, assets, cutoff, "stock"),
    )
