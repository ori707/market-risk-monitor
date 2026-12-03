"""
ETF·개별 주식 수집 모듈 (#4)
 
위험도 순위(안전 ETF TOP 10, 위험 주식 TOP 10)에 쓸 후보 종목을 정하고,
종목별 일별 종가를 market_daily 테이블에 저장한다.
전처리·중복 방지 저장·수집 기간 결정은 #3의 market_collector 함수를 그대로 사용한다.
 
실행 (저장소 최상위 폴더, venv 활성화 상태)
    python -m collector.asset_collector --select   # 제외 종목 정리 + 후보 선정 + 5년치 수집
    python -m collector.asset_collector            # 등록된 ETF·주식의 최근 종가만 추가 수집 (매일)
    python -m collector.asset_collector --full     # 등록된 ETF·주식을 전체 기간 다시 수집
 
후보 선정 기준 (--select)
- ETF       : 시가총액 상위부터, 레버리지·인버스·현금성(CD금리, 머니마켓 등) 제외
- 개별 주식 : KOSPI·KOSDAQ 시가총액 상위부터, 우선주 제외
- 공통      : 점수 계산에 필요한 거래일 수(MIN_ROWS)가 안 되는 종목 제외, 같은 종목코드는 한 번만
- 기준을 통과한 종목이 유형별 목표 개수(TARGET_COUNT)가 될 때까지 위에서부터 채운다.
- 시가총액이 비어 있으면 종가 × 상장주식수로 채운다. 그래도 절반 이상 비어 있으면
  (장 시작 전처럼 제공처가 시세를 아직 채우지 않은 경우) 그 유형은 새로 고르지 않고
  기존 등록 종목을 그대로 유지한다. 순서를 모르는 채로 고르면 '큰 종목부터' 기준이 깨지기 때문.
 
제외 정책 (후보와 기존 DB 종목에 똑같이 적용)
- --select 실행 시, 이미 등록된 ETF·주식 중 제외 기준에 걸리는 종목은
  assets·market_daily·risk_score에서 한 트랜잭션으로 삭제한다.
- 매일 갱신에서는 제외 기준에 걸리는 등록 종목을 건너뛴다. (삭제는 --select에서만)
 
저장
- 종목 등록(assets)과 가격 저장(market_daily)은 한 트랜잭션으로 처리한다.
  둘 중 하나라도 실패하면 둘 다 롤백되어, 가격 없는 종목이 등록되지 않는다.
 
DB 연결과 FinanceDataReader는 실제로 필요한 함수 안에서만 불러온다.
그래서 .env(DB_URL)가 없어도 후보 선정 규칙은 import해서 테스트할 수 있다.
"""
import argparse
import logging
import socket
import sys
import time
 
import pandas as pd
 
from collector.market_collector import (
    DEFAULT_YEARS,
    UPSERT_SQL,
    _get_engine,
    clean_close,
    decide_start,
    get_last_date,
    positive_int,
    save,
)
 
logger = logging.getLogger("asset_collector")
 
TARGET_COUNT = {"etf": 40, "stock": 40}   # 유형별 목표 후보 수 (#1 리뷰에서 30~50개로 합의)
MIN_SELECTED = 10                         # 순위 TOP 10을 만들 수 있는 최소 고유 종목 수
 
# 최소 거래일 252일(약 1년)
# - #6 종목 위험도는 '같은 날 같은 유형 종목끼리' 비교(횡단면 백분위)하므로
#   지표 계산에 필요한 1년치(고점 대비 하락률 252일)만 있으면 점수가 나온다.
# - #5 시장 종합은 자기 과거 1년 분포와 비교하므로 504일이 필요하지만,
#   그 대상은 지수(KS11)라 이 기준과 관계없다.
MIN_ROWS = 252
 
SCAN_LIMIT = 150          # 유형별로 위에서부터 최대 몇 개까지 검사할지
REQUEST_DELAY = 0.2       # 데이터 제공처 부담을 줄이기 위한 요청 간격(초)
REQUEST_TIMEOUT = 30      # 외부 데이터 조회 한 번의 최대 대기 시간(초)
 
STOCK_MARKETS = ("KOSPI", "KOSDAQ")
 
# 이름에 이 단어가 있는 ETF는 후보에서 제외
EXCLUDE_ETF_KEYWORDS = [
    # 레버리지·인버스: 일반 투자 상품과 성격이 달라 추천 대상에서 제외
    "레버리지", "인버스", "2X", "3X",
    # 현금성: 가격이 거의 움직이지 않아 '안전 TOP 10'을 독차지하므로 제외
    "CD금리", "KOFR", "SOFR", "머니마켓", "단기자금", "MMF", "초단기", "단기채", "단기통안채", "금리액티브",
]
 
UPSERT_ASSET_SQL = """
    INSERT INTO assets (ticker, symbol, name, type, market, unit)
    VALUES (:ticker, NULL, :name, :type, :market, 'KRW') AS new
    ON DUPLICATE KEY UPDATE name = new.name, market = new.market
"""
 
 
class MarketCapUnavailable(RuntimeError):
    """제공처 목록에 시가총액(또는 종가·상장주식수)이 대부분 비어 있어 순위를 정할 수 없음."""
 
 
# ---------------------------------------------------------------------
# 제외 정책 (후보와 기존 등록 종목에 똑같이 쓰는 한 가지 기준)
# ---------------------------------------------------------------------
def exclusion_reason(ticker: str, name: str, asset_type: str, market: str | None = None) -> str | None:
    """제외 대상이면 이유를, 아니면 None을 돌려준다."""
    if asset_type == "etf":
        lowered = str(name).lower()
        for keyword in EXCLUDE_ETF_KEYWORDS:
            if keyword.lower() in lowered:
                return f"ETF 제외 키워드 '{keyword}'"
    elif asset_type == "stock":
        if not str(ticker).endswith("0"):
            return "우선주"
        if market is not None and str(market).upper() not in STOCK_MARKETS:
            return f"대상 시장 아님({market})"
    return None
 
 
def excluded_assets(assets: pd.DataFrame) -> pd.DataFrame:
    """등록 종목(ticker, name, type, market) 중 제외 기준에 걸리는 것과 이유."""
    reasons = [
        exclusion_reason(r.ticker, r.name, r.type, r.market)
        for r in assets.itertuples(index=False)
    ]
    result = assets.assign(reason=reasons)
    return result[result["reason"].notna()].reset_index(drop=True)
 
 
# ---------------------------------------------------------------------
# 후보 목록 만들기 (인터넷·DB 없이 테스트 가능한 순수 함수)
# ---------------------------------------------------------------------
def _pick_column(df: pd.DataFrame, candidates: list[str]) -> str:
    """FinanceDataReader 버전에 따라 컬럼 이름이 조금씩 달라서, 있는 이름을 골라 쓴다."""
    for name in candidates:
        if name in df.columns:
            return name
    raise KeyError(f"필요한 컬럼이 없습니다: {candidates} / 실제 컬럼: {list(df.columns)}")
 
 
def _market_cap(listing: pd.DataFrame, kind: str) -> pd.Series:
    """
    시가총액을 구한다. 제공처 응답에서 시가총액이 빠지는 경우가 있어 단계적으로 대신한다.
    1) MarCap/Marcap 컬럼  2) 비어 있으면 종가 × 상장주식수
    그래도 절반 이상 비어 있으면 MarketCapUnavailable (순위를 정할 수 없음)
    """
    cap_col = next((c for c in ("MarCap", "Marcap") if c in listing.columns), None)
    cap = (pd.to_numeric(listing[cap_col], errors="coerce") if cap_col
           else pd.Series(float("nan"), index=listing.index))
 
    if cap.isna().any() and {"Close", "Stocks"} <= set(listing.columns):
        estimated = (pd.to_numeric(listing["Close"], errors="coerce")
                     * pd.to_numeric(listing["Stocks"], errors="coerce"))
        cap = cap.fillna(estimated)
 
    missing = int(cap.isna().sum())
    if len(cap) and missing * 2 > len(cap):
        raise MarketCapUnavailable(
            f"{kind}: {len(cap)}개 중 {missing}개의 시가총액을 알 수 없습니다 (장 시작 전이면 장중에 다시 실행)")
    if missing:
        logger.warning("%s: 시가총액이 비어 있는 %d개 종목은 목록 맨 뒤에서 검사합니다.", kind, missing)
    return cap
 
 
def _finish(df: pd.DataFrame, kind: str) -> pd.DataFrame:
    """제외 정책 적용 → 시가총액 순 정렬(빈 값은 뒤) → 종목코드 중복 제거."""
    reasons = [exclusion_reason(r.ticker, r.name, kind, r.market) for r in df.itertuples(index=False)]
    df = df[[r is None for r in reasons]]
    df = df.sort_values("cap", ascending=False, na_position="last", kind="stable")
    df = df.drop_duplicates("ticker", keep="first").copy()
    df["type"] = kind
    return df[["ticker", "name", "type", "market"]].reset_index(drop=True)
 
 
def etf_candidates(listing: pd.DataFrame) -> pd.DataFrame:
    """ETF 목록에서 제외 기준을 적용하고 시가총액 큰 순으로 정렬한다."""
    code = _pick_column(listing, ["Symbol", "Code"])
    df = pd.DataFrame({
        "ticker": listing[code].astype(str).str.zfill(6),
        "name": listing["Name"].astype(str).str.strip(),
        "market": "KRX",
        "cap": _market_cap(listing, "etf"),
    })
    return _finish(df, "etf")
 
 
def stock_candidates(listing: pd.DataFrame) -> pd.DataFrame:
    """KRX 주식 목록에서 KOSPI·KOSDAQ 보통주만 남기고 시가총액 큰 순으로 정렬한다."""
    code = _pick_column(listing, ["Code", "Symbol"])
    _pick_column(listing, ["Market"])
    df = pd.DataFrame({
        "ticker": listing[code].astype(str).str.zfill(6),
        "name": listing["Name"].astype(str).str.strip(),
        "market": listing["Market"].astype(str).str.upper(),
        "cap": _market_cap(listing, "stock"),
    })
    return _finish(df, "stock")
 
 
# ---------------------------------------------------------------------
# 외부 연결 (필요할 때만 불러옴)
# ---------------------------------------------------------------------
def _set_timeout() -> None:
    """FinanceDataReader 요청이 응답 없이 멈추지 않도록 기본 대기 시간을 건다."""
    socket.setdefaulttimeout(REQUEST_TIMEOUT)
 
 
def fetch_raw(ticker: str, start) -> pd.DataFrame:
    """FinanceDataReader로 start 이후 원본 데이터를 받는다."""
    import FinanceDataReader as fdr
    return fdr.DataReader(ticker, start.isoformat())
 
 
def fetch_listings() -> tuple[pd.DataFrame, pd.DataFrame]:
    """ETF 목록과 KRX 주식 목록을 받는다."""
    import FinanceDataReader as fdr
    return fdr.StockListing("ETF/KR"), fdr.StockListing("KRX")
 
 
def store_asset(row, df: pd.DataFrame) -> int:
    """종목 등록과 종가 저장을 한 트랜잭션으로 처리한다. 실패하면 둘 다 롤백."""
    from sqlalchemy import text
    with _get_engine().begin() as conn:
        conn.execute(text(UPSERT_ASSET_SQL), {
            "ticker": row.ticker,
            "name": row.name[:50],   # name 컬럼이 VARCHAR(50)
            "type": row.type,
            "market": row.market,
        })
        conn.execute(text(UPSERT_SQL), df[["ticker", "date", "close"]].to_dict("records"))
    return len(df)
 
 
def registered_assets() -> pd.DataFrame:
    """assets에 등록된 ETF·개별 주식 (ticker, name, type, market)."""
    from sqlalchemy import text
    with _get_engine().connect() as conn:
        rows = conn.execute(text(
            "SELECT ticker, name, type, market FROM assets "
            "WHERE type IN ('etf', 'stock') ORDER BY type, ticker"
        )).fetchall()
    return pd.DataFrame(rows, columns=["ticker", "name", "type", "market"])
 
 
def purge_assets(tickers: list[str]) -> None:
    """종목과 그 종가·위험도 기록을 한 트랜잭션으로 삭제한다 (FK 순서: 자식 테이블 먼저)."""
    if not tickers:
        return
    from sqlalchemy import bindparam, text
    with _get_engine().begin() as conn:
        for table in ("risk_score", "market_daily", "assets"):
            stmt = text(f"DELETE FROM {table} WHERE ticker IN :tickers").bindparams(
                bindparam("tickers", expanding=True))
            conn.execute(stmt, {"tickers": list(tickers)})
 
 
# ---------------------------------------------------------------------
# 후보 선정 + 수집 (--select)
# ---------------------------------------------------------------------
def purge_excluded() -> int:
    """이미 등록된 종목에 제외 정책을 적용해 걸리는 종목을 삭제한다. 삭제 수를 돌려준다."""
    targets = excluded_assets(registered_assets())
    for r in targets.itertuples(index=False):
        logger.warning("제외 정책 적용: %s %s (%s) → 삭제", r.ticker, r.name, r.reason)
    purge_assets(targets["ticker"].tolist())
    return len(targets)
 
 
def select_and_collect(candidates: pd.DataFrame, target: int, years: int) -> int:
    """
    candidates를 위에서부터 검사해 거래일 수가 충분한 종목을 target개까지 등록·수집한다.
    등록에 성공한 고유 종목 수를 돌려준다.
    """
    start = decide_start(None, years=years)
    kept: set[str] = set()
    for row in candidates.head(SCAN_LIMIT).itertuples(index=False):
        if len(kept) >= target:
            break
        if row.ticker in kept:   # 같은 종목코드가 두 번 나와도 한 번만 센다
            continue
        try:
            df = clean_close(fetch_raw(row.ticker, start), row.ticker)
            if len(df) < MIN_ROWS:
                logger.info("%s %s: 거래일 %d일 < %d일, 제외", row.ticker, row.name, len(df), MIN_ROWS)
                continue
            count = store_asset(row, df)
        except Exception:
            logger.exception("%s %s: 수집·저장 실패, 건너뜀 (저장은 롤백됨)", row.ticker, row.name)
            continue
        finally:
            time.sleep(REQUEST_DELAY)
 
        kept.add(row.ticker)
        logger.info("[%s %d/%d] %s %s: %d행 저장", row.type, len(kept), target, row.ticker, row.name, count)
 
    if len(kept) < target and not candidates.empty:
        logger.warning("%s: 목표 %d개 중 %d개만 등록했습니다.", candidates["type"].iloc[0], target, len(kept))
    return len(kept)
 
 
def run_select(years: int) -> bool:
    _set_timeout()
    removed = purge_excluded()
    etf_list, stock_list = fetch_listings()
 
    ok = True
    summary = []
    for kind, listing, make in [("etf", etf_list, etf_candidates), ("stock", stock_list, stock_candidates)]:
        try:
            candidates = make(listing)
        except MarketCapUnavailable as e:
            # 순서를 모르는 채로 고르지 않는다. 기존 등록 종목을 그대로 쓴다.
            current = registered_assets()
            kept = int((current["type"] == kind).sum())
            logger.warning("%s → 새로 고르지 않고 기존 등록 종목 %d개를 유지합니다.", e, kept)
            summary.append(f"{kind} 기존 {kept}개 유지")
        else:
            logger.info("%s 후보 %d개 검사 시작 (목표 %d개)", kind, len(candidates), TARGET_COUNT[kind])
            kept = select_and_collect(candidates, TARGET_COUNT[kind], years)
            summary.append(f"{kind} {kept}/{TARGET_COUNT[kind]}")
        if kept < MIN_SELECTED:
            logger.error("%s: 고유 종목 %d개 < 최소 %d개", kind, kept, MIN_SELECTED)
            ok = False
    logger.info("선정 결과: %s, 제외 정책으로 삭제 %d개", ", ".join(summary), removed)
    return ok
 
 
# ---------------------------------------------------------------------
# 매일 갱신 (기본 실행) / 전체 재수집 (--full)
# ---------------------------------------------------------------------
def run_update(years: int, full: bool = False) -> bool:
    """등록된 ETF·주식을 수집한다. 제외 대상은 건너뛰고, 나머지가 전부 성공하면 True."""
    _set_timeout()
    assets = registered_assets()
    if assets.empty:
        logger.error("등록된 ETF·주식이 없습니다. --select로 먼저 후보를 선정하세요.")
        return False
 
    excluded = excluded_assets(assets)
    for r in excluded.itertuples(index=False):
        logger.warning("%s %s: 제외 정책 대상(%s)이라 건너뜀. --select로 정리하세요.", r.ticker, r.name, r.reason)
    targets = assets[~assets["ticker"].isin(excluded["ticker"])]
 
    saved, failed = 0, []
    for ticker in targets["ticker"]:
        try:
            last_date = get_last_date(ticker)
            start = decide_start(last_date, years=years, full=full)
            df = clean_close(fetch_raw(ticker, start), ticker)
 
            # 빈 응답은 항상 실패로 본다. (#3 market_collector와 같은 기준)
            # 추가 수집은 '마지막 저장일 7일 전'부터 요청하므로 이미 저장된 거래일이
            # 반드시 포함된다. 그런데도 비었으면 제공처 오류다.
            if df.empty:
                logger.error("%s: 받은 데이터가 없습니다 (start=%s, 마지막 저장일=%s)",
                             ticker, start, last_date)
                failed.append(ticker)
                continue
 
            count = save(df)
            saved += 1
            logger.info("%s: %d행 저장", ticker, count)
        except Exception:
            logger.exception("%s: 수집 실패", ticker)
            failed.append(ticker)
        finally:
            time.sleep(REQUEST_DELAY)
 
    logger.info("갱신 결과: 성공 %d개, 실패 %d개, 제외 건너뜀 %d개%s",
                saved, len(failed), len(excluded), f" (실패: {', '.join(failed)})" if failed else "")
    return not failed
 
 
def main() -> int:
    parser = argparse.ArgumentParser(description="ETF·개별 주식 종가 수집 (#4)")
    parser.add_argument("--select", action="store_true",
                        help="제외 종목 정리 후 시가총액 기준으로 후보를 선정하고 전체 기간 수집")
    parser.add_argument("--full", action="store_true",
                        help="등록된 ETF·주식을 저장 여부와 관계없이 전체 기간 다시 수집")
    parser.add_argument("--years", type=positive_int, default=DEFAULT_YEARS,
                        help=f"처음 수집할 기간(년, 1 이상), 기본 {DEFAULT_YEARS}")
    args = parser.parse_args()
 
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    if args.select:
        ok = run_select(args.years)
    else:
        ok = run_update(args.years, full=args.full)
    return 0 if ok else 1
 
 
if __name__ == "__main__":
    sys.exit(main())
