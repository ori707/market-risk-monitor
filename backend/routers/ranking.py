from fastapi import APIRouter, Query

from backend.schemas.ranking import (
    RankingType,
    RankingOrder,
    RankingResponse,
)
from backend.mock.ranking import MOCK_ASSET_RISKS
from backend.mock.risk import MOCK_DATE

router = APIRouter(
    prefix="/api/risk",
    tags=["Ranking"],
)

@router.get("/ranking", response_model=RankingResponse)
def get_ranking(
    type: RankingType,
    order: RankingOrder = "asc",
    limit: int = Query(default=10, ge=1, le=100),
):
    assets = [
        asset for asset in MOCK_ASSET_RISKS
        if asset["type"] == type
    ]

    sorted_assets = sorted(
        assets,
        key=lambda asset: asset["score"],
        reverse=(order == "desc"),
    )

    selected_assets = sorted_assets[:limit]

    data = [
        {
            "rank": rank,
            **asset,
        }
        for rank, asset in enumerate(
            selected_assets,
            start=1,
        )
    ]

    return {
        "date": MOCK_DATE,
        "type": type,
        "order": order,
        "limit": limit,
        "universe_size": len(assets),
        "count": len(data),
        "data": data,
    }