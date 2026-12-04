from datetime import timedelta

from fastapi import APIRouter, Query

from backend.schemas.market import (
    MarketSymbol,
    MarketTodayResponse,
    MarketHistoryResponse,
)
from backend.mock.market import (
    MARKET_CONFIG,
    MOCK_MARKET_TODAY,
    MOCK_MARKET_HISTORY,
)
from backend.mock.risk import MOCK_DATE

router = APIRouter(
    prefix="/api/market",
    tags=["Market"],
)

@router.get("/today", response_model=MarketTodayResponse)
def get_market_today():
    return MOCK_MARKET_TODAY

@router.get("/history", response_model=MarketHistoryResponse)
def get_market_history(
    symbol: MarketSymbol,
    days: int = Query(default=1095, ge=1, le=1095),
):
    config = MARKET_CONFIG[symbol]

    end_date = MOCK_DATE
    start_date = end_date - timedelta(days=days - 1)

    data = [
        item for item in MOCK_MARKET_HISTORY[symbol]
        if start_date <= item["date"] <= end_date
    ]

    return {
        "symbol": symbol,
        "name": config["name"],
        "unit": config["unit"],
        "days": days,
        "start_date": start_date,
        "end_date": end_date,
        "count": len(data),
        "data": data,
    }