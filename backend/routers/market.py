from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.engine import Connection

from backend.schemas.market import MarketHistoryResponse, MarketSymbol, MarketTodayResponse
from backend.services import queries
from backend.services.database import get_connection

router = APIRouter(prefix="/api/market", tags=["Market"])


@router.get("/today", response_model=MarketTodayResponse)
def get_market_today(connection: Connection = Depends(get_connection)):
    return {"data": queries.market_today(connection)}


@router.get("/history", response_model=MarketHistoryResponse)
def get_market_history(
    symbol: MarketSymbol,
    days: int = Query(default=1095, ge=1, le=1095),
    connection: Connection = Depends(get_connection),
):
    asset = queries.market_assets(connection).get(symbol)
    if asset is None:
        raise HTTPException(404, "Market indicator is not registered")
    return queries.market_history(connection, asset, days)