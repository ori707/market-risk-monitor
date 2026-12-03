# market-risk-monitor

주식시장 종합 위험도, 시장 지표, ETF·개별 주식 위험도 순위를 보여 주는 대시보드입니다.

## 백엔드 실행

백엔드와 공용 DB 모듈(`db/connection.py`, `db/schema.sql`)이 함께 있는 통합 저장소의 루트에서 실행합니다. 백엔드 브랜치에서 API 단위 테스트를 실행할 때는 MySQL 연결이 필요하지 않습니다.

`market_risk_env`가 없으면 `conda create -n market_risk_env python=3.11`로 만듭니다.

```powershell
conda activate market_risk_env
python -m pip install -r requirements.txt
```

준비된 MySQL의 접속 정보를 루트의 `.env`에 있는 `DB_URL`로 설정합니다. 통합 저장소의 `.env.example`을 참고하거나 프로세스 환경 변수로 지정할 수 있습니다.

```dotenv
DB_URL=mysql+pymysql://USER:PASSWORD@127.0.0.1:3306/DATABASE?charset=utf8mb4
```

MySQL 계정에는 `assets`, `market_daily`, `risk_score` 조회 권한이 필요합니다. API는 저장된 가격과 위험도 결과를 조회합니다. `market_daily`에는 시장 지표 종가가, `risk_score`에는 시장 종합(`KS11`)과 ETF·주식의 산출 점수가 필요합니다.

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

기본 주소는 `http://127.0.0.1:8000`입니다. `/docs`에서 API를 실행할 수 있습니다. `/health`로 프로세스 상태를, `/api/assets`로 DB 조회 가능 여부를 확인합니다. DB 설정이나 연결에 문제가 있으면 DB 조회 API는 HTTP 503을 반환합니다.

| 확인할 기능 | 요청 경로 |
| --- | --- |
| 최신 시장 종합 점수 및 90일 추이 | `/api/risk/today`, `/api/risk/history?days=90` |
| 최신 KOSPI·NASDAQ·환율·VIX | `/api/market/today` |
| KOSPI·NASDAQ 3년 추이 | `/api/market/history?symbol=kospi&days=1095`, `/api/market/history?symbol=nasdaq&days=1095` |
| VIX·원/달러 추이 | `/api/market/history?symbol=vix&days=90`, `/api/market/history?symbol=usdkrw&days=90` |
| ETF·주식 TOP 10 | `/api/risk/ranking?type=etf&order=asc&limit=10`, `/api/risk/ranking?type=stock&order=desc&limit=10` |

시계열은 해당 지표나 위험도의 마지막 유효 관측일을 기준으로 달력 일수를 적용합니다. 순위는 유형별 최신 산출일 한 날짜의 유효 점수만 비교합니다. 위험도 등급은 응답 점수의 25·50·75점 경계를 기준으로 계산합니다. 산출 점수가 없으면 최신 위험도 점수는 `null`, 추이와 순위 목록은 비어 있습니다.

## 테스트

```powershell
python -m pytest -q
```
