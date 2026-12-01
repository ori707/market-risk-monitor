from datetime import date
from typing import Literal
from pydantic import BaseModel, Field

from backend.schemas.risk import RiskScore, RiskLevel

RankingType = Literal["etf", "stock"]
RankingOrder = Literal["asc", "desc"]

class AssetRiskIndicators(BaseModel):
    volatility: RiskScore | None
    drawdown: RiskScore | None
    ma_gap: RiskScore | None

class RankingItem(BaseModel):
    rank: int = Field(ge=1)
    ticker: str
    name: str
    type: RankingType
    market: str
    score: RiskScore
    level: RiskLevel
    indicators: AssetRiskIndicators
    reason: str

class RankingResponse(BaseModel):
    date: date
    type: RankingType
    order: RankingOrder
    limit: int = Field(ge=1, le=100)
    universe_size: int = Field(ge=0)
    count: int = Field(ge=0)
    data: list[RankingItem]