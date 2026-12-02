"""
ETF·개별 주식 수집 모듈 (#4)

위험도 순위(안전 ETF TOP 10, 위험 주식 TOP 10)에 쓸 후보 종목을 정하고,
종목별 일별 종가를 market_daily 테이블에 저장한다.
전처리·중복 방지 저장은 #3의 market_collector 함수를 그대로 사용한다.

실행 (저장소 최상위 폴더, venv 활성화 상태)
    python -m collector.asset_collector --select   # 후보 선정 + 3년치 수집 (처음 한 번, 후보를 새로 고를 때)
    python -m collector.asset_collector            # 등록된 ETF·주식의 최근 종가만 추가 수집 (매일)

후보 선정 기준 (--select)
- ETF       : 시가총액 상위부터, 레버리지·인버스·현금성(CD금리, 머니마켓 등) 제외
- 개별 주식 : KOSPI·KOSDAQ 시가총액 상위부터, 우선주 제외
- 공통      : 점수 계산에 필요한 거래일 수(MIN_ROWS)가 안 되는 종목 제외
- 기준을 통과한 종목이 유형별 목표 개수(TARGET_COUNT)가 될 때까지 위에서부터 채운다.
- 이미 등록된 종목은 지우지 않는다. (이름·시장 정보만 갱신)
"""
import argparse
import logging
import sys
import time

import FinanceDataReader as fdr
import pandas as pd
from sqlalchemy import text

from collector.market_collector import (
    DEFAULT_YEARS,
    clean_close,
    decide_start,
    get_last_date,
    save,
)
from db.connection import engine

logger = logging.getLogger("asset_collector")

TARGET_COUNT = {"etf": 40, "stock": 40}   # 유형별 목표 후보 수 (#1 리뷰에서 30~50개로 합의)
MIN_ROWS = 504                            # 점수 계산에 필요한 최소 거래일 (고점 252일 + 백분위 252일)
SCAN_LIMIT = 150                          # 유형별로 위에서부터 최대 몇 개까지 검사할지
REQUEST_DELAY = 0.2                       # 데이터 제공처 부담을 줄이기 위한 요청 간격(초)

# 이름에 이 단어가 있는 ETF는 후보에서 제외
EXCLUDE_ETF_KEYWORDS = [
    # 레버리지·인버스: 일반 투자 상품과 성격이 달라 추천 대상에서 제외
    "레버리지", "인버스", "2X", "3X",
    # 현금성: 가격이 거의 움직이지 않아 '안전 TOP 10'을 독차지하므로 제외
    "CD금리", "KOFR", "SOFR", "머니마켓", "단기자금", "MMF", "초단기", "단기채", "단기통안채", "금리액티브",
]

UPSERT_ASSET_SQL = text(
    """
    INSERT INTO assets (ticker, symbol, name, type, market, unit)
    VALUES (:ticker, NULL, :name, :type, :market, 'KRW') AS new
    ON DUPLICATE KEY UPDATE name = new.name, market = new.market
    """
)


# ---------------------------------------------------------------------
# 후보 목록 만들기 (인터넷·DB 없이 테스트 가능한 순수 함수)
# ---------------------------------------------------------------------
def _pick_column(df: pd.DataFrame, candidates: list[str]) -> str:
    """FinanceDataReader 버전에 따라 컬럼 이름이 조금씩 달라서, 있는 이름을 골라 쓴다."""
    for name in candidates:
        if name in df.columns:
            return name
    raise KeyError(f"필요한 컬럼이 없습니다: {candidates} / 실제 컬럼: {list(df.columns)}")


def etf_candidates(listing: pd.DataFrame) -> pd.DataFrame:
    """ETF 목록에서 제외 기준을 적용하고 시가총액 큰 순으로 정렬한다."""
    code = _pick_column(listing, ["Symbol", "Code"])
    cap = _pick_column(listing, ["MarCap", "Marcap"])

    df = pd.DataFrame({
        "ticker": listing[code].astype(str).str.zfill(6),
        "name": listing["Name"].astype(str).str.strip(),
        "cap": pd.to_numeric(listing[cap], errors="coerce"),
    })
    pattern = "|".join(EXCLUDE_ETF_KEYWORDS)
    df = df[~df["name"].str.contains(pattern, case=False, regex=True)]
    df = df.dropna(subset=["cap"]).sort_values("cap", ascending=False)
    df["type"] = "etf"
    df["market"] = "KRX"
    return df[["ticker", "name", "type", "market"]].reset_index(drop=True)


def stock_candidates(listing: pd.DataFrame) -> pd.DataFrame:
    """KRX 주식 목록에서 KOSPI·KOSDAQ 보통주만 남기고 시가총액 큰 순으로 정렬한다."""
    code = _pick_column(listing, ["Code", "Symbol"])
    cap = _pick_column(listing, ["Marcap", "MarCap"])

    df = pd.DataFrame({
        "ticker": listing[code].astype(str).str.zfill(6),
        "name": listing["Name"].astype(str).str.strip(),
        "market": listing["Market"].astype(str).str.upper(),
        "cap": pd.to_numeric(listing[cap], errors="coerce"),
    })
    df = df[df["market"].isin(["KOSPI", "KOSDAQ"])]
    df = df[df["ticker"].str.endswith("0")]   # 우선주(끝자리 5, 7, 9, K 등) 제외
    df = df.dropna(subset=["cap"]).sort_values("cap", ascending=False)
    df["type"] = "stock"
    return df[["ticker", "name", "type", "market"]].reset_index(drop=True)


# ---------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------
def upsert_asset(row) -> None:
    """종목을 assets에 등록한다. 이미 있으면 이름·시장만 갱신한다."""
    with engine.begin() as conn:
        conn.execute(UPSERT_ASSET_SQL, {
            "ticker": row.ticker,
            "name": row.name[:50],   # name 컬럼이 VARCHAR(50)
            "type": row.type,
            "market": row.market,
        })


def registered_tickers() -> list[str]:
    """assets에 등록된 ETF·개별 주식 코드."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT ticker FROM assets WHERE type IN ('etf', 'stock') ORDER BY type, ticker"
        )).scalars().all()
    return list(rows)


# ---------------------------------------------------------------------
# 후보 선정 + 3년치 수집 (--select)
# ---------------------------------------------------------------------
def select_and_collect(candidates: pd.DataFrame, target: int, years: int) -> int:
    """
    candidates를 위에서부터 검사해 거래일 수가 충분한 종목을 target개까지 등록·수집한다.
    등록한 종목 수를 돌려준다.
    """
    start = decide_start(None, years=years)
    kept = 0
    for row in candidates.head(SCAN_LIMIT).itertuples(index=False):
        if kept >= target:
            break
        try:
            raw = fdr.DataReader(row.ticker, start.isoformat())
            df = clean_close(raw, row.ticker)
        except Exception:
            logger.exception("%s %s: 수집 실패, 건너뜀", row.ticker, row.name)
            continue
        finally:
            time.sleep(REQUEST_DELAY)

        if len(df) < MIN_ROWS:
            logger.info("%s %s: 거래일 %d일 < %d일, 제외", row.ticker, row.name, len(df), MIN_ROWS)
            continue

        upsert_asset(row)   # FK 때문에 종가보다 먼저 assets에 등록
        save(df)
        kept += 1
        logger.info("[%s %d/%d] %s %s: %d행 저장", row.type, kept, target, row.ticker, row.name, len(df))

    if kept < target:
        logger.warning("%s: 목표 %d개 중 %d개만 등록했습니다.", candidates["type"].iloc[0], target, kept)
    return kept


def run_select(years: int) -> bool:
    etf_list = fdr.StockListing("ETF/KR")
    stock_list = fdr.StockListing("KRX")

    ok = True
    for kind, candidates in [("etf", etf_candidates(etf_list)), ("stock", stock_candidates(stock_list))]:
        logger.info("%s 후보 %d개 검사 시작 (목표 %d개)", kind, len(candidates), TARGET_COUNT[kind])
        kept = select_and_collect(candidates, TARGET_COUNT[kind], years)
        ok = ok and kept >= 10   # 순위 TOP 10을 만들 수 있는 최소 개수
    return ok


# ---------------------------------------------------------------------
# 매일 갱신 (기본 실행)
# ---------------------------------------------------------------------
def run_update(years: int) -> bool:
    tickers = registered_tickers()
    if not tickers:
        logger.error("등록된 ETF·주식이 없습니다. --select로 먼저 후보를 선정하세요.")
        return False

    all_ok = True
    for ticker in tickers:
        try:
            last_date = get_last_date(ticker)
            start = decide_start(last_date, years=years)
            df = clean_close(fdr.DataReader(ticker, start.isoformat()), ticker)
            count = save(df)
            logger.info("%s: %d행 저장", ticker, count)
        except Exception:
            logger.exception("%s: 수집 실패", ticker)
            all_ok = False
        finally:
            time.sleep(REQUEST_DELAY)
    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="ETF·개별 주식 종가 수집 (#4)")
    parser.add_argument("--select", action="store_true",
                        help="시가총액 기준으로 후보를 선정하고 3년치를 수집")
    parser.add_argument("--years", type=int, default=DEFAULT_YEARS,
                        help=f"처음 수집할 기간(년), 기본 {DEFAULT_YEARS}")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    ok = run_select(args.years) if args.select else run_update(args.years)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
