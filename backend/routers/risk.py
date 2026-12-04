from datetime import timedelta

from fastapi import APIRouter, Query

from backend.schemas.risk import (
    RiskTodayResponse,
    RiskHistoryResponse,
)
from backend.mock.risk import (
    MOCK_DATE,
    MOCK_RISK_TODAY,
    MOCK_RISK_HISTORY,
)

router = APIRouter(
    prefix="/api/risk",
    tags=["Risk"],
)

@router.get("/today", response_model=RiskTodayResponse)
def get_risk_today():
    return MOCK_RISK_TODAY

@router.get("/history", response_model=RiskHistoryResponse)
def get_risk_history(
    days: int = Query(default=90, ge=1, le=1095),
):
    end_date = MOCK_DATE
    start_date = end_date - timedelta(days=days - 1)

    data = [
        item for item in MOCK_RISK_HISTORY
        if start_date <= item["date"] <= end_date
    ]

    return {
        "ticker": "KOSPI",
        "days": days,
        "start_date": start_date,
        "end_date": end_date,
        "count": len(data),
        "data": data,
    }