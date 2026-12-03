from fastapi import APIRouter, Depends
from sqlalchemy.engine import Connection

from backend.schemas.assets import AssetFilter, AssetsResponse
from backend.services.database import get_connection
from backend.services.queries import list_assets

router = APIRouter(prefix="/api/assets", tags=["Assets"])


@router.get("", response_model=AssetsResponse)
def get_assets(type: AssetFilter = "all", connection: Connection = Depends(get_connection)):
    data = list_assets(connection, type)
    return {"type": type, "count": len(data), "data": data}