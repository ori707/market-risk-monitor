from datetime import date
from typing import Literal
from pydantic import BaseModel, Field

MarketSymbol = Literal["kospi", "nasdaq", "usdkrw", "vix"]

class MarketTodayItem(BaseModel):
    symbol: MarketSymbol
    name: str
    date: date
    value: float | None
    change: float | None
    change_rate: float | None
    unit: str

class MarketTodayResponse(BaseModel):
    data: list[MarketTodayItem]

class MarketHistoryItem(BaseModel):
    date: date
    value: float | None

class MarketHistoryResponse(BaseModel):
    symbol: MarketSymbol
    name: str
    unit: str
    days: int = Field(ge=1, le=1095)
    start_date: date
    end_date: date
    count: int = Field(ge=0)
    data: list[MarketHistoryItem]