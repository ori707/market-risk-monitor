"""
시장 지표 수집 모듈 (#3)

assets 테이블에 type = 'index'로 등록된 종목
(KS11 KOSPI, IXIC NASDAQ, USD/KRW 원/달러 환율, VIX)의 일별 종가를
FinanceDataReader로 받아 market_daily 테이블에 저장한다.

실행 (저장소 최상위 폴더, venv 활성화 상태)
    python -m collector.market_collector              # 기본 실행
    python -m collector.market_collector --years 3    # 처음 수집 기간을 3년으로
    python -m collector.market_collector --full       # 저장 여부와 관계없이 전체 기간 다시 수집

동작 방식
- DB에 데이터가 없으면 최근 N년치(기본 5년)를 받는다.
- 데이터가 있으면 마지막 저장일 7일 전부터 받는다.
  (최근 며칠은 제공처에서 값이 수정되는 경우가 있어 겹쳐서 다시 받는다)
- 같은 (ticker, date)가 이미 있으면 종가만 갱신하므로
  여러 번 실행해도 중복 저장되지 않는다.
- 한 종목이 실패해도 나머지는 계속 수집하고,
  실패가 하나라도 있으면 종료 코드 1을 돌려준다. (cron에서 실패 확인용)

DB 연결은 실제로 DB가 필요한 함수 안에서만 불러온다.
그래서 .env(DB_URL)가 없어도 전처리·수집 기간 결정 함수는 import해서 테스트할 수 있다.
"""
import argparse
import logging
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd

logger = logging.getLogger("market_collector")

# 처음 수집 기간(년)
# 위험도 점수는 약 2년(504거래일)의 준비 구간이 지나야 나오므로,
# 5년을 받으면 약 3년치 점수를 만들 수 있다. (/api/risk/history 최대 1095일과 맞춤)
DEFAULT_YEARS = 5
OVERLAP_DAYS = 7    # 추가 수집 시 마지막 저장일보다 며칠 앞부터 다시 받을지

# 같은 (ticker, date)가 있으면 INSERT 대신 close만 갱신한다. (MySQL 8.0.19 이상 문법)
UPSERT_SQL = """
    INSERT INTO market_daily (ticker, date, close)
    VALUES (:ticker, :date, :close) AS new
    ON DUPLICATE KEY UPDATE close = new.close
"""


# ---------------------------------------------------------------------
# DB 연결 (필요할 때만 불러옴)
# ---------------------------------------------------------------------
def _get_engine():
    """db.connection을 실제로 DB가 필요할 때만 불러온다. (.env 없이도 모듈 import 가능)"""
    from db.connection import engine
    return engine


# ---------------------------------------------------------------------
# DB 조회
# ---------------------------------------------------------------------
def get_index_tickers() -> list[str]:
    """assets에 등록된 index 종목 코드를 가져온다."""
    from sqlalchemy import text
    with _get_engine().connect() as conn:
        rows = conn.execute(
            text("SELECT ticker FROM assets WHERE type = 'index' ORDER BY ticker")
        ).scalars().all()
    return list(rows)


def get_last_date(ticker: str) -> date | None:
    """해당 종목이 market_daily에 마지막으로 저장된 날짜 (없으면 None)."""
    from sqlalchemy import text
    with _get_engine().connect() as conn:
        return conn.execute(
            text("SELECT MAX(date) FROM market_daily WHERE ticker = :t"),
            {"t": ticker},
        ).scalar()


# ---------------------------------------------------------------------
# 수집 기간 결정
# ---------------------------------------------------------------------
def positive_int(value: str) -> int:
    """--years 인자 검사: 1 이상의 정수만 허용한다."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"정수를 입력하세요: {value}")
    if number < 1:
        raise argparse.ArgumentTypeError(f"1 이상의 정수를 입력하세요: {value}")
    return number


def decide_start(
    last_date: date | None,
    years: int = DEFAULT_YEARS,
    full: bool = False,
    today: date | None = None,
) -> date:
    """수집 시작일을 정한다."""
    if years < 1:
        raise ValueError("years must be at least 1")
    today = today or date.today()
    if full or last_date is None:
        return today - timedelta(days=365 * years)
    return last_date - timedelta(days=OVERLAP_DAYS)


# ---------------------------------------------------------------------
# 수집 및 전처리
# ---------------------------------------------------------------------
def clean_close(raw: pd.DataFrame, ticker: str, today: date | None = None) -> pd.DataFrame:
    """
    FinanceDataReader 결과를 market_daily 형식(ticker, date, close)으로 정리한다.

    - Close 컬럼만 사용
    - 날짜를 date 타입으로 변환 (시간대 정보 제거)
    - 숫자가 아니거나, 무한대(inf)이거나, 0 이하인 종가, 결측치(NaN) 제거
      ※ 결측일을 앞 값으로 채우지 않는다. DB에는 실제 거래된 날만 저장
    - 같은 날짜가 여러 번 있으면 마지막 값만 사용
    - 오늘 이후 날짜 제거, 날짜 오름차순 정렬
    """
    columns = ["ticker", "date", "close"]
    if raw is None or raw.empty or "Close" not in raw.columns:
        return pd.DataFrame(columns=columns)

    df = raw[["Close"]].rename(columns={"Close": "close"})

    index = pd.to_datetime(df.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    df.index = index

    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df[np.isfinite(df["close"]) & (df["close"] > 0)]   # NaN, inf, -inf, 0 이하 제거
    df = df[~df.index.duplicated(keep="last")].sort_index()

    today = today or date.today()
    df = df[df.index.date <= today]

    df = df.reset_index(names="date")
    df["date"] = df["date"].dt.date
    df["ticker"] = ticker
    return df[columns].reset_index(drop=True)


def fetch_close(ticker: str, start: date) -> pd.DataFrame:
    """FinanceDataReader로 start 이후 종가를 받아 정리한다."""
    import FinanceDataReader as fdr
    raw = fdr.DataReader(ticker, start.isoformat())
    return clean_close(raw, ticker)


# ---------------------------------------------------------------------
# 저장
# ---------------------------------------------------------------------
def save(df: pd.DataFrame) -> int:
    """정리된 데이터를 market_daily에 저장(중복 시 갱신)하고 처리한 행 수를 돌려준다."""
    if df.empty:
        return 0
    from sqlalchemy import text
    rows = [
        {"ticker": r.ticker, "date": r.date, "close": float(r.close)}
        for r in df.itertuples(index=False)
    ]
    with _get_engine().begin() as conn:  # 끝나면 자동 커밋, 오류 시 자동 롤백
        conn.execute(text(UPSERT_SQL), rows)
    return len(rows)


# ---------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------
def collect(years: int = DEFAULT_YEARS, full: bool = False) -> bool:
    """모든 index 종목을 수집한다. 전부 성공하면 True."""
    tickers = get_index_tickers()
    if not tickers:
        logger.error("assets에 index 종목이 없습니다. db/schema.sql을 먼저 적용하세요.")
        return False

    all_ok = True
    for ticker in tickers:
        try:
            last_date = get_last_date(ticker)
            start = decide_start(last_date, years, full)
            df = fetch_close(ticker, start)

            # 빈 응답은 항상 실패로 본다.
            # - 처음 수집: 3~5년치를 요청했는데 비었으면 코드 오류나 제공처 문제
            # - 추가 수집: '마지막 저장일 7일 전'부터 요청하므로 이미 DB에 있는
            #   거래일이 반드시 포함된다. 그런데도 비었으면 제공처 오류다.
            if df.empty:
                logger.error(
                    "%s: 받은 데이터가 없습니다 (start=%s, 마지막 저장일=%s)",
                    ticker, start, last_date,
                )
                all_ok = False
                continue

            count = save(df)
            logger.info(
                "%s: %s ~ %s, %d행 저장",
                ticker, df["date"].iloc[0], df["date"].iloc[-1], count,
            )
        except Exception:
            logger.exception("%s: 수집 실패", ticker)
            all_ok = False

    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="시장 지표 일별 종가 수집 (#3)")
    parser.add_argument("--years", type=positive_int, default=DEFAULT_YEARS,
                        help=f"처음 수집할 기간(년, 1 이상), 기본 {DEFAULT_YEARS}")
    parser.add_argument("--full", action="store_true",
                        help="저장된 데이터와 관계없이 전체 기간 다시 수집")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    return 0 if collect(years=args.years, full=args.full) else 1


if __name__ == "__main__":
    sys.exit(main())
