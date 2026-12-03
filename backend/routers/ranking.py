from fastapi import APIRouter, Depends, Query
from sqlalchemy.engine import Connection

from backend.schemas.ranking import RankingOrder, RankingResponse, RankingType
from backend.services.database import get_connection
from backend.services.queries import ranking

router = APIRouter(prefix="/api/risk", tags=["Ranking"])


@router.get("/ranking", response_model=RankingResponse)
def get_ranking(
    type: RankingType,
    order: RankingOrder = "asc",
    limit: int = Query(default=10, ge=1, le=100),
    connection: Connection = Depends(get_connection),
):
    return ranking(connection, type, order, limit)