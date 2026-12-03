from fastapi import APIRouter, Depends, Query
from sqlalchemy.engine import Connection

from backend.analysis.market_risk import MARKET_RISK_WEIGHTS
from backend.schemas.risk import RiskHistoryResponse, RiskTodayResponse
from backend.services import queries
from backend.services.database import get_connection

router = APIRouter(prefix="/api/risk", tags=["Risk"])

WEIGHTS = {
    "volatility": MARKET_RISK_WEIGHTS["volatility"],
    "drawdown": MARKET_RISK_WEIGHTS["drawdown"],
    "ma_gap": MARKET_RISK_WEIGHTS["ma_deviation"],
    "fx": MARKET_RISK_WEIGHTS["fx_change"],
}


@router.get("/today", response_model=RiskTodayResponse)
def get_risk_today(connection: Connection = Depends(get_connection)):
    row = queries.latest_market_risk(connection)
    return {
        "ticker": "KOSPI",
        "date": row["date"] if row else queries.today(),
        "score": row.get("score"),
        "level": row.get("level"),
        "indicators": {key: row.get(key) for key in WEIGHTS},
        "weights": WEIGHTS,
    }


@router.get("/history", response_model=RiskHistoryResponse)
def get_risk_history(
    days: int = Query(default=90, ge=1, le=1095),
    connection: Connection = Depends(get_connection),
):
    return {"ticker": "KOSPI", **queries.risk_history(connection, days)}