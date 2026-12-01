from typing import Literal
from pydantic import BaseModel, Field

AssetType = Literal["stock", "etf", "index"]
AssetFilter = Literal["all", "stock", "etf", "index"]

class AssetItem(BaseModel):
    ticker: str
    name: str
    type: AssetType
    market: str

class AssetsResponse(BaseModel):
    type: AssetFilter
    count: int = Field(ge=0)
    data: list[AssetItem]