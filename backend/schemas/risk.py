from datetime import date
from typing import Literal, Annotated
from pydantic import BaseModel, Field

RiskScore = Annotated[float, Field(ge=0, le=100)]
Weight = Annotated[float, Field(ge=0, le=1)]
RiskLevel = Literal["안전", "보통", "주의", "위험"]

class RiskIndicators(BaseModel):
    volatility: RiskScore | None
    drawdown: RiskScore | None
    ma_gap: RiskScore | None
    fx: RiskScore | None

class RiskWeights(BaseModel):
    volatility: Weight
    drawdown: Weight
    ma_gap: Weight
    fx: Weight

class RiskTodayResponse(BaseModel):
    ticker: str
    date: date
    score: RiskScore | None
    level: RiskLevel | None
    indicators: RiskIndicators
    weights: RiskWeights

class RiskHistoryItem(BaseModel):
    date: date
    score: RiskScore | None
    level: RiskLevel | None

class RiskHistoryResponse(BaseModel):
    ticker: str
    days: int = Field(ge=1, le=1095)
    start_date: date
    end_date: date
    count: int = Field(ge=0)
    data: list[RiskHistoryItem]