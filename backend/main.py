from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.schemas.common import RootResponse, HealthResponse
from backend.routers import assets, risk, ranking, market

app = FastAPI(
    title="Market Risk Monitor API",
    description="주식시장 위험도 분석 및 모니터링 API",
    version="0.1.0",
)

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

# API Router 등록
app.include_router(assets.router)
app.include_router(risk.router)
app.include_router(ranking.router)
app.include_router(market.router)

@app.get("/", response_model=RootResponse)
def root():
    return {"message": "Market Risk Monitor API"}

@app.get("/health", response_model=HealthResponse)
def health_check():
    return {"status": "ok"}