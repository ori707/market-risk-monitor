from fastapi import APIRouter

from backend.schemas.assets import AssetFilter, AssetsResponse
from backend.mock.assets import MOCK_ASSETS

router = APIRouter(
    prefix="/api/assets",
    tags=["Assets"],
)

@router.get("", response_model=AssetsResponse)
def get_assets(type: AssetFilter = "all"):
    if type == "all":
        data = MOCK_ASSETS
    else:
        data = [
            asset for asset in MOCK_ASSETS
            if asset["type"] == type
        ]

    return {
        "type": type,
        "count": len(data),
        "data": data,
    }