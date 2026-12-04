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

### 조회 API

전체 응답 스키마는 실행 중인 서버의 `/openapi.json`에서 확인합니다.

| GET 경로 | 조회 인자 및 응답 |
| --- | --- |
| `/api/assets` | `type`은 `all`(기본값), `etf`, `stock`, `index`. 자산 목록과 건수를 반환합니다. |
| `/api/market/today` | 최신 KOSPI·NASDAQ·원/달러·VIX 값과 직전 관측일 대비 등락을 반환합니다. |
| `/api/market/history` | `symbol`은 `kospi`, `nasdaq`, `usdkrw`, `vix` 중 하나가 필수입니다. `days`는 1~1,095일이며 기본값은 1,095일입니다. |
| `/api/risk/today` | 최신 시장 종합 점수, 등급, 세부 지표와 가중치를 반환합니다. |
| `/api/risk/history` | `days`는 1~1,095일이며 기본값은 90일입니다. 시장 위험도 시계열을 반환합니다. |
| `/api/risk/ranking` | `type`은 `etf` 또는 `stock`이 필수입니다. `order`를 생략하면 ETF는 `asc`, 주식은 `desc`입니다. 명시한 `asc` 또는 `desc`는 유형과 관계없이 적용합니다. `limit`은 1~100이고 기본값은 10입니다. 응답의 `order`는 실제 적용한 방향입니다. |

시계열은 해당 지표나 위험도의 마지막 유효 관측일을 기준으로 달력 일수를 적용합니다. 순위는 유형별 최신 산출일 한 날짜의 유효 점수만 비교합니다. 위험도 등급은 응답 점수의 25·50·75점 경계를 기준으로 계산합니다. 산출 점수가 없으면 최신 위험도 점수는 `null`, 추이와 순위 목록은 비어 있습니다.

### DB 읽기·계산 어댑터

공용 SQLAlchemy 엔진에서 연결을 열고, 갱신 작업이 계산할 거래일을 `datetime.date`로 전달합니다. 한 번 호출하면 시장 시계열과 그 거래일의 ETF·주식 결과를 함께 받습니다.

```python
from datetime import date

from backend.services.risk_calculation import calculate_risk_snapshot
from db.connection import engine

with engine.connect() as connection:
    result = calculate_risk_snapshot(connection, as_of_date=date(2026, 12, 2))

market = result.market.reset_index()
etfs = result.etf
stocks = result.stock
```

`calculate_risk_snapshot`은 `assets`에 등록된 분석 대상의 `market_daily` 종가를 기준일까지 조회합니다. 날짜를 정렬하고 유효한 양수 종가만 사용합니다. 날짜를 해석할 수 없거나 종가가 누락·비수치·무한대·0 이하인 관측은 제외합니다. 같은 종목·날짜에 같은 유효 종가가 여러 번 있으면 한 번 사용하고, 서로 다른 유효 종가가 있으면 그 날짜를 제외합니다.

반환값의 `as_of_date`는 요청한 거래일입니다. `market`은 KOSPI와 원/달러의 공통 관측일을 오름차순으로 담으며 날짜는 이름이 `date`인 인덱스입니다. `etf`와 `stock`은 같은 기준일에 각각 비교한 전체 결과입니다. 기준일의 유효 종가가 없는 종목은 제외되고, 전 거래일 점수로 채우지 않습니다. 가격 이력이 부족하면 시장의 계산 준비 구간과 단독 후보군 점수는 `NaN`으로 남고, 비교할 데이터가 없으면 빈 DataFrame을 반환합니다. 기존 계산 함수의 원시 지표도 함께 반환합니다.

#### `risk_score` 저장 모듈 계약

| 저장 컬럼 | 시장 시계열 | ETF·주식 결과 |
| --- | --- | --- |
| `ticker` | `KS11` | `ticker` |
| `date` | 인덱스 `date` | 컬럼 `date` |
| `volatility`, `drawdown` | `volatility_score`, `drawdown_score` | 동일 |
| `ma_gap` | `ma_deviation_score` | 동일 |
| `fx` | `fx_change_score` | SQL `NULL` |
| `score`, `level` | `score`, `level` | 동일 |

어댑터는 조회와 계산까지 수행합니다. 저장 담당 모듈은 점수가 없는 행을 제외하고, `date`를 DB 날짜로 변환하며, 저장 계약에 맞춰 점수를 소수점 두 자리로 반올림하고 저장 점수 기준으로 등급을 일치시킵니다. 지표에는 원시 수치 대신 위 표의 정규화 점수를 사용합니다. 연결·트랜잭션과 `(ticker, date)` 기준 저장 및 재실행 처리는 호출자가 관리합니다.

## 테스트

```powershell
python -m pytest -q
```

실제 MySQL 통합 테스트는 `RISK_TEST_MYSQL_URL`을 지정한 경우에 실행합니다. 테스트용 DB와 `CREATE TEMPORARY TABLES` 권한이 있는 계정을 사용합니다. 테스트는 연결 안에서만 보이는 임시 테이블에 가격을 준비하고, 연결이 닫히면 해당 테이블이 제거됩니다.

```powershell
$env:RISK_TEST_MYSQL_URL = 'mysql+pymysql://USER:PASSWORD@127.0.0.1:3306/DATABASE?charset=utf8mb4'
python -m pytest -q tests/test_risk_calculation_mysql.py
```

### 백엔드 제출 점검

| 항목 | 상태 |
| --- | --- |
| 거래일 기준 DB 조회·전처리와 시장·종목 전체 계산 | 로컬 구현 및 테스트 완료 |
| 저장 모듈 호출 인터페이스와 컬럼 계약 | 로컬 구현 및 문서화 완료 |
| 순위 기본값, 명시적 정렬, OpenAPI 호환성 | 로컬 구현 및 테스트 완료 |
| 공용 DB 모듈 및 통합 브랜치 | 배포 트리에 공용 `db.connection`과 최신 의존성이 필요합니다. 선행 #19의 5173 CORS도 통합 시 포함합니다. |
| 영구 저장·자동 갱신 후 이어지는 화면 검증 | 저장·갱신 모듈 연결 이후 확인합니다. |
