"""매일 자동 갱신: 수집 → 위험도 계산 → risk_score 저장을 한 번에 실행한다 (#15).
 
사용법
    python -m scheduler.run_daily                # 평소 (최근 7일만 다시 계산·저장)
    python -m scheduler.run_daily --full         # 처음 1회 (시장 전체 기간, 종목 최근 1년)
    python -m scheduler.run_daily --skip-collect # 수집 없이 계산·저장만
 
종료 코드: 모든 단계 성공 0, 하나라도 실패 1 (cron 로그에서 확인)
"""
import argparse
import fcntl
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
 
import pandas as pd
 
log = logging.getLogger("run_daily")
 
MARKET_TICKER = "KS11"
FX_TICKER = "USD/KRW"
ASSET_TYPES = ("etf", "stock")
 
RECENT_DAYS = 7            # 평소에 다시 계산·저장하는 기간 (달력 기준)
FULL_ASSET_DAYS = 365      # --full 때 종목 위험도를 계산하는 기간
PRICE_LOOKBACK_DAYS = 500  # 종목 지표 계산에 필요한 과거 가격 (252거래일 ≈ 365일 + 여유)
LOCK_PATH = Path("/tmp/market-risk-monitor.lock")
 
 
def _get_engine():
    from db.connection import engine
    return engine
 
 
def positive_int(value):
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"정수가 아닙니다: {value}")
    if number < 1:
        raise argparse.ArgumentTypeError(f"1 이상이어야 합니다: {value}")
    return number
 
 
# ---------- DB 읽기 ----------
 
def load_close(tickers, start=None):
    """market_daily에서 종가를 읽어 {ticker: 날짜 인덱스 Series}로 돌려준다."""
    from sqlalchemy import bindparam, text
 
    sql = "SELECT ticker, date, close FROM market_daily WHERE ticker IN :tickers"
    params = {"tickers": list(tickers)}
    if start is not None:
        sql += " AND date >= :start"
        params["start"] = start
    stmt = text(sql + " ORDER BY ticker, date").bindparams(bindparam("tickers", expanding=True))
 
    with _get_engine().connect() as conn:
        rows = conn.execute(stmt, params).fetchall()
 
    df = pd.DataFrame(rows, columns=["ticker", "date", "close"])
    prices = {}
    for ticker, group in df.groupby("ticker"):
        prices[ticker] = pd.Series(
            group["close"].astype(float).to_numpy(),
            index=pd.to_datetime(group["date"]),
            name=ticker,
        )
    return prices
 
 
def load_assets(asset_type):
    """assets에서 한 유형(etf/stock)의 ticker, name, type을 읽는다."""
    from sqlalchemy import text
 
    with _get_engine().connect() as conn:
        rows = conn.execute(
            text("SELECT ticker, name, type FROM assets WHERE type = :t ORDER BY ticker"),
            {"t": asset_type},
        ).fetchall()
    return pd.DataFrame(rows, columns=["ticker", "name", "type"])
 
 
# ---------- 단계 ----------
 
def step_collect(years, full):
    """#3 시장 지표, #4 ETF·주식 가격을 수집한다."""
    from collector.asset_collector import run_update
    from collector.market_collector import collect
 
    ok = True
    for name, func in (("시장 지표", collect), ("ETF·주식", run_update)):
        try:
            if func(years=years, full=full):
                log.info("수집 성공: %s", name)
            else:
                log.error("수집 실패: %s", name)
                ok = False
        except Exception:
            log.exception("수집 중 예외: %s", name)
            ok = False
    return ok
 
 
def step_market_risk(since):
    """KS11 + USD/KRW로 시장 종합 위험도를 계산해 저장한다 (#5)."""
    from backend.analysis.market_risk import calc_risk
    from db.risk_writer import save_market_risk
 
    prices = load_close([MARKET_TICKER, FX_TICKER])
    missing = [t for t in (MARKET_TICKER, FX_TICKER) if t not in prices]
    if missing:
        log.error("시장 위험도: 가격 데이터 없음 %s", missing)
        return False
 
    result = calc_risk(prices[MARKET_TICKER], prices[FX_TICKER])
    saved = save_market_risk(result, since=since)
    log.info("시장 위험도 저장: %d행 (since=%s)", saved, since)
    if saved == 0:
        log.error("시장 위험도: 저장할 점수가 없음")
        return False
    return True
 
 
def step_asset_risk(since):
    """ETF·주식을 날짜별로 같은 유형끼리 비교해 위험도를 저장한다 (#6)."""
    from backend.analysis.asset_risk import score_assets
    from db.risk_writer import save_asset_risk
 
    ok = True
    since_ts = pd.Timestamp(since)
    for asset_type in ASSET_TYPES:
        try:
            assets = load_assets(asset_type)
            if assets.empty:
                log.error("%s: 등록된 종목 없음", asset_type)
                ok = False
                continue
 
            prices = load_close(assets["ticker"], start=since - timedelta(days=PRICE_LOOKBACK_DAYS))
            dates = sorted({d for s in prices.values() for d in s.index if d >= since_ts})
 
            saved = 0
            for as_of in dates:
                saved += save_asset_risk(score_assets(prices, assets, as_of, asset_type))
 
            log.info("%s 위험도 저장: %d행 (%d일)", asset_type, saved, len(dates))
            if saved == 0:
                log.error("%s: 저장할 점수가 없음", asset_type)
                ok = False
        except Exception:
            log.exception("%s 위험도 계산 중 예외", asset_type)
            ok = False
    return ok
 
 
def run(years, full=False, days=RECENT_DAYS, skip_collect=False, today=None):
    """전체 단계를 실행한다. 한 단계가 실패해도 다음 단계는 계속한다."""
    today = today or date.today()
    market_since = None if full else today - timedelta(days=days)
    asset_since = today - timedelta(days=FULL_ASSET_DAYS if full else days)
 
    steps = []
    if not skip_collect:
        steps.append(("수집", lambda: step_collect(years, full)))
    steps.append(("시장 위험도", lambda: step_market_risk(market_since)))
    steps.append(("종목 위험도", lambda: step_asset_risk(asset_since)))
 
    all_ok = True
    for name, func in steps:
        log.info("=== %s 시작 ===", name)
        try:
            ok = func()
        except Exception:
            log.exception("%s 단계 예외", name)
            ok = False
        if not ok:
            all_ok = False
        log.info("=== %s %s ===", name, "완료" if ok else "실패")
    return all_ok
 
 
def acquire_lock(path=None):
    """이미 실행 중이면 None. cron이 겹쳐 돌아도 한 번만 실행되게 한다."""
    handle = open(path or LOCK_PATH, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle
 
 
def main(argv=None):
    from collector.market_collector import DEFAULT_YEARS
 
    parser = argparse.ArgumentParser(description="수집 → 위험도 계산 → 저장 자동 갱신")
    parser.add_argument("--full", action="store_true", help="전체 기간 다시 수집·계산")
    parser.add_argument("--days", type=positive_int, default=RECENT_DAYS,
                        help=f"다시 계산·저장할 최근 일수 (기본 {RECENT_DAYS})")
    parser.add_argument("--years", type=positive_int, default=DEFAULT_YEARS,
                        help="처음 수집할 때 받을 기간(년)")
    parser.add_argument("--skip-collect", action="store_true", help="수집 없이 계산·저장만")
    args = parser.parse_args(argv)
 
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
 
    lock = acquire_lock()
    if lock is None:
        log.warning("이미 실행 중이라 이번 실행은 건너뜁니다.")
        return 0
 
    try:
        ok = run(args.years, full=args.full, days=args.days, skip_collect=args.skip_collect)
    finally:
        lock.close()
 
    log.info("전체 결과: %s", "성공" if ok else "실패 있음")
    return 0 if ok else 1
 
 
if __name__ == "__main__":
    sys.exit(main())
