"""
ETF·개별 주식 수집 모듈 단위 테스트 (#4)
 
인터넷과 DB 없이 돌아간다. (.env의 DB_URL이 없어도 실행 가능)
실행: python -m pytest tests/test_asset_collector.py -q
"""
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
 
import pandas as pd
import pytest
 
import collector.asset_collector as ac
from collector.asset_collector import etf_candidates, excluded_assets, stock_candidates
 
REPO_ROOT = Path(__file__).resolve().parents[1]
 
 
def fake_etf_listing():
    """FinanceDataReader StockListing('ETF/KR') 모양의 가짜 목록."""
    return pd.DataFrame({
        "Symbol": ["069500", "459580", "122630", "252670", "360750", "423160", "114260"],
        "Name": [
            "KODEX 200",
            "KODEX CD금리액티브(합성)",
            "KODEX 레버리지",
            "KODEX 200선물인버스2X",
            "TIGER 미국S&P500",
            "KODEX KOFR금리액티브(합성)",
            "KODEX 국고채3년",
        ],
        "MarCap": [100, 900, 80, 70, 200, 500, 50],
    })
 
 
def fake_krx_listing():
    """FinanceDataReader StockListing('KRX') 모양의 가짜 목록."""
    return pd.DataFrame({
        "Code": ["005930", "005935", "000660", "196170", "123456", "373220"],
        "Name": ["삼성전자", "삼성전자우", "SK하이닉스", "알테오젠", "코넥스종목", "LG에너지솔루션"],
        "Market": ["KOSPI", "KOSPI", "KOSPI", "KOSDAQ", "KONEX", "KOSPI"],
        "Marcap": [500, 80, 300, 50, 10, 100],
    })
 
 
def fake_prices(rows: int) -> pd.DataFrame:
    """FinanceDataReader DataReader 모양의 가짜 종가 (최근 날짜까지)."""
    idx = pd.bdate_range(end="2026-11-27", periods=rows, name="Date")
    return pd.DataFrame({"Close": range(100, 100 + rows)}, index=idx).astype(float)
 
 
# ---------------------------------------------------------------------
# 후보 선정 규칙
# ---------------------------------------------------------------------
# 1. ETF: 레버리지·인버스·현금성 제외
def test_etf_excludes_leverage_inverse_cash():
    names = etf_candidates(fake_etf_listing())["name"].tolist()
 
    assert "KODEX 레버리지" not in names
    assert "KODEX 200선물인버스2X" not in names
    assert "KODEX CD금리액티브(합성)" not in names
    assert "KODEX KOFR금리액티브(합성)" not in names
 
 
# 2. ETF: 일반 주식형·채권형은 남고 시가총액 큰 순
def test_etf_sorted_by_market_cap():
    df = etf_candidates(fake_etf_listing())
 
    assert df["ticker"].tolist() == ["360750", "069500", "114260"]
    assert set(df["type"]) == {"etf"}
    assert set(df["market"]) == {"KRX"}
 
 
# 3. 주식: 우선주·코넥스 제외, 시가총액 큰 순
def test_stock_filters_and_sort():
    df = stock_candidates(fake_krx_listing())
 
    assert df["ticker"].tolist() == ["005930", "000660", "373220", "196170"]
    assert set(df["type"]) == {"stock"}
    assert df.loc[df["ticker"] == "196170", "market"].item() == "KOSDAQ"
 
 
# 4. 종목 코드는 항상 6자리 문자열
def test_ticker_zero_padding():
    listing = pd.DataFrame({"Code": [5930], "Name": ["삼성전자"], "Market": ["KOSPI"], "Marcap": [1]})
    assert stock_candidates(listing)["ticker"].tolist() == ["005930"]
 
 
# 5. 컬럼 이름이 다른 버전도 처리 (MarCap / Marcap)
def test_column_name_variants():
    listing = fake_etf_listing().rename(columns={"MarCap": "Marcap"})
    assert len(etf_candidates(listing)) == 3
 
 
# 6. 종목코드 컬럼이 없으면 원인을 알려주는 오류
def test_missing_column_error():
    with pytest.raises(KeyError):
        stock_candidates(pd.DataFrame({"Name": ["x"], "Market": ["KOSPI"]}))
 
 
# ---------------------------------------------------------------------
# 시가총액 결측 대응 (리뷰 필수 1)
# ---------------------------------------------------------------------
# 7. 시가총액도 종가도 비어 있으면(장 시작 전) 순위를 정할 수 없다고 알림
def test_stock_marcap_unavailable_raises():
    listing = fake_krx_listing().assign(Marcap=float("nan"), Close="-", Stocks=100)
    with pytest.raises(ac.MarketCapUnavailable):
        stock_candidates(listing)
 
 
# 8. 시가총액 컬럼이 아예 없으면 종가 × 상장주식수로 계산
def test_stock_marcap_column_missing_uses_close_times_stocks():
    listing = fake_krx_listing().drop(columns=["Marcap"]).assign(
        Close=[1, 1, 1, 1, 1, 1], Stocks=[10, 10, 30, 99, 10, 20])
    df = stock_candidates(listing)
 
    assert df["ticker"].tolist() == ["196170", "000660", "373220", "005930"]
 
 
# 9. 일부만 비어 있으면 그 종목만 종가 × 상장주식수로 채움
def test_stock_marcap_partial_missing_filled():
    listing = fake_krx_listing().assign(
        Marcap=[500, 80, None, 50, 10, 100], Close=[0, 0, 100, 0, 0, 0], Stocks=[0, 0, 9, 0, 0, 0])
    df = stock_candidates(listing)
 
    assert df["ticker"].tolist() == ["000660", "005930", "373220", "196170"]
 
 
# ---------------------------------------------------------------------
# 중복 후보 제거 (리뷰 필수 4)
# ---------------------------------------------------------------------
# 10. 같은 종목코드가 목록에 두 번 있어도 후보에는 한 번만
def test_duplicate_tickers_removed():
    listing = pd.concat([fake_krx_listing(), fake_krx_listing().head(1)], ignore_index=True)
    df = stock_candidates(listing)
 
    assert df["ticker"].tolist().count("005930") == 1
 
 
# ---------------------------------------------------------------------
# 기존 등록 종목에 제외 정책 적용 (리뷰 필수 2)
# ---------------------------------------------------------------------
def registered():
    return pd.DataFrame({
        "ticker": ["069500", "122630", "005930", "005935", "373220"],
        "name": ["KODEX 200", "KODEX 레버리지", "삼성전자", "삼성전자우", "LG에너지솔루션"],
        "type": ["etf", "etf", "stock", "stock", "stock"],
        "market": ["KRX", "KRX", "KOSPI", "KOSPI", "KOSPI"],
    })
 
 
# 11. 후보와 같은 기준으로 등록 종목의 제외 대상을 찾음
def test_excluded_assets_same_policy():
    df = excluded_assets(registered())
 
    assert df["ticker"].tolist() == ["122630", "005935"]
    assert df["reason"].tolist() == ["ETF 제외 키워드 '레버리지'", "우선주"]
 
 
# ---------------------------------------------------------------------
# 수집 흐름 (DB·인터넷 대신 가짜 함수 사용)
# ---------------------------------------------------------------------
@pytest.fixture
def fake_env(monkeypatch):
    """DB·인터넷을 쓰는 함수들을 가짜로 바꾼다."""
    state = {"saved": [], "stored": [], "prices": {}, "registered": pd.DataFrame(
        columns=["ticker", "name", "type", "market"]), "last_date": {}, "purged": [],
        "store_error": set()}
    monkeypatch.setattr(ac, "REQUEST_DELAY", 0)
 
    def fake_fetch(ticker, start):
        response = state["prices"][ticker]
        if isinstance(response, Exception):
            raise response
        return response
 
    def fake_store(row, df):
        if row.ticker in state["store_error"]:
            raise RuntimeError("DB 오류")
        state["stored"].append(row.ticker)
        return len(df)
 
    monkeypatch.setattr(ac, "fetch_raw", fake_fetch)
    monkeypatch.setattr(ac, "save", lambda df: state["saved"].append(df["ticker"].iloc[0]) or len(df))
    monkeypatch.setattr(ac, "store_asset", fake_store)
    monkeypatch.setattr(ac, "registered_assets", lambda: state["registered"].copy())
    monkeypatch.setattr(ac, "purge_assets", lambda tickers: state["purged"].extend(tickers))
    monkeypatch.setattr(ac, "get_last_date", lambda t: state["last_date"].get(t))
    return state
 
 
# 12. 선정: 거래일이 부족한 종목은 건너뛰고 다음 종목으로 목표 개수를 채움
def test_select_skips_short_history(fake_env):
    fake_env["prices"] = {
        "005930": fake_prices(600),
        "000660": fake_prices(200),   # 252일 미만 → 제외
        "373220": fake_prices(600),
    }
    candidates = stock_candidates(fake_krx_listing())
 
    kept = ac.select_and_collect(candidates, target=2, years=5)
 
    assert kept == 2
    assert fake_env["stored"] == ["005930", "373220"]
 
 
# 13. 선정: 한 종목에서 예외가 나도 건너뛰고 계속 진행
def test_select_continues_after_exception(fake_env):
    fake_env["prices"] = {
        "005930": RuntimeError("network"),
        "000660": fake_prices(600),
    }
    candidates = stock_candidates(fake_krx_listing())
 
    kept = ac.select_and_collect(candidates, target=1, years=5)
 
    assert kept == 1
    assert fake_env["stored"] == ["000660"]
 
 
# 14. 선정: 저장(트랜잭션)이 실패한 종목은 등록 수에 세지 않음 (리뷰 필수 3)
def test_select_store_failure_not_counted(fake_env):
    fake_env["prices"] = {"005930": fake_prices(600), "000660": fake_prices(600)}
    fake_env["store_error"] = {"005930"}
    candidates = stock_candidates(fake_krx_listing())
 
    kept = ac.select_and_collect(candidates, target=1, years=5)
 
    assert kept == 1
    assert fake_env["stored"] == ["000660"]
 
 
# 15. 선정: 후보에 같은 종목이 다시 나와도 한 번만 세고 저장 (리뷰 필수 4)
def test_select_counts_unique_tickers(fake_env):
    fake_env["prices"] = {"005930": fake_prices(600), "000660": fake_prices(600)}
    row = {"name": "x", "type": "stock", "market": "KOSPI"}
    candidates = pd.DataFrame([{"ticker": "005930", **row}, {"ticker": "005930", **row},
                               {"ticker": "000660", **row}])
 
    kept = ac.select_and_collect(candidates, target=5, years=5)
 
    assert kept == 2
    assert fake_env["stored"] == ["005930", "000660"]
 
 
# 16. --select: 먼저 등록된 제외 대상을 삭제하고, 고유 종목 수로 성공 판단 (리뷰 필수 2·4)
def test_run_select_purges_then_checks_unique_count(fake_env, monkeypatch):
    fake_env["registered"] = registered()
    monkeypatch.setattr(ac, "fetch_listings", lambda: (fake_etf_listing(), fake_krx_listing()))
    fake_env["prices"] = {t: fake_prices(600) for t in
                          ["360750", "069500", "114260", "005930", "000660", "373220", "196170"]}
 
    ok = ac.run_select(years=5)
 
    assert fake_env["purged"] == ["122630", "005935"]
    assert ok is False   # 가짜 목록이라 유형별 고유 종목이 10개 미만
 
 
# 17. --select: 주식 시가총액을 모르면 새로 고르지 않고 기존 등록 종목 유지
def test_run_select_keeps_existing_when_marcap_unavailable(fake_env, monkeypatch):
    existing = pd.DataFrame({"ticker": [f"{i:05d}0" for i in range(12)], "name": "x",
                             "type": "stock", "market": "KOSPI"})
    fake_env["registered"] = existing
    no_cap = fake_krx_listing().assign(Marcap=float("nan"), Close="-", Stocks=100)
    big_etf = pd.DataFrame({"Symbol": [f"{i:05d}9" for i in range(12)], "Name": [f"E{i}" for i in range(12)],
                            "MarCap": range(12, 0, -1)})
    monkeypatch.setattr(ac, "fetch_listings", lambda: (big_etf, no_cap))
    fake_env["prices"] = {t: fake_prices(600) for t in big_etf["Symbol"]}
 
    ok = ac.run_select(years=5)
 
    assert ok is True                                   # ETF 12개 + 기존 주식 12개 유지
    assert all(t.endswith("9") for t in fake_env["stored"])   # 주식은 새로 저장하지 않음
 
 
# 18. 갱신: 제외 대상 등록 종목은 건너뛰고 나머지만 수집
def test_update_skips_excluded(fake_env):
    fake_env["registered"] = registered()
    fake_env["prices"] = {t: fake_prices(5) for t in ["069500", "005930", "373220"]}
 
    assert ac.run_update(years=5) is True
    assert fake_env["saved"] == ["069500", "005930", "373220"]
    assert fake_env["purged"] == []   # 삭제는 --select에서만
 
 
# 19. 갱신: 이미 데이터가 있는 종목도 빈 응답이면 실패, 다른 종목은 계속 저장
def test_update_empty_response_is_failure(fake_env):
    fake_env["registered"] = registered().iloc[[0, 2]]
    fake_env["last_date"] = {"005930": date(2026, 11, 27), "069500": date(2026, 11, 27)}
    fake_env["prices"] = {"005930": pd.DataFrame(), "069500": fake_prices(5)}
 
    assert ac.run_update(years=5) is False
    assert fake_env["saved"] == ["069500"]
 
 
# 20. 갱신: 등록된 종목이 없으면 실패
def test_update_without_registered_tickers(fake_env):
    assert ac.run_update(years=5) is False
 
 
# ---------------------------------------------------------------------
# 한 트랜잭션 저장 (리뷰 필수 3)
# ---------------------------------------------------------------------
class FakeConn:
    def __init__(self, log, fail_on=None):
        self.log, self.fail_on = log, fail_on
 
    def execute(self, sql, params=None):
        if self.fail_on and self.fail_on in str(sql):
            raise RuntimeError("저장 실패")
        self.log.append(str(sql))
 
 
class FakeBegin:
    """engine.begin(): 블록 안에서 예외가 나면 그동안 실행한 문장을 모두 취소(롤백)한다."""
    def __init__(self, engine):
        self.engine, self.pending = engine, []
 
    def __enter__(self):
        return FakeConn(self.pending, self.engine.fail_on)
 
    def __exit__(self, exc_type, *rest):
        self.engine.begins += 1
        if exc_type is None:
            self.engine.committed.extend(self.pending)
        return False
 
 
class FakeEngine:
    def __init__(self, fail_on=None):
        self.fail_on, self.committed, self.begins = fail_on, [], 0
 
    def begin(self):
        return FakeBegin(self)
 
 
def asset_row():
    return pd.DataFrame([{"ticker": "005930", "name": "삼성전자", "type": "stock",
                          "market": "KOSPI"}]).itertuples(index=False).__next__()
 
 
def price_rows():
    return pd.DataFrame({"ticker": ["005930"], "date": [date(2026, 11, 27)], "close": [100.0]})
 
 
# 21. 종목 등록과 종가 저장이 같은 트랜잭션 하나에서 실행
def test_store_asset_single_transaction(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(ac, "_get_engine", lambda: engine)
 
    assert ac.store_asset(asset_row(), price_rows()) == 1
    assert engine.begins == 1
    assert "INSERT INTO assets" in engine.committed[0]
    assert "market_daily" in engine.committed[1]
 
 
# 22. 종가 저장이 실패하면 종목 등록도 롤백
def test_store_asset_rolls_back_on_failure(monkeypatch):
    engine = FakeEngine(fail_on="market_daily")
    monkeypatch.setattr(ac, "_get_engine", lambda: engine)
 
    with pytest.raises(RuntimeError):
        ac.store_asset(asset_row(), price_rows())
    assert engine.committed == []
 
 
# ---------------------------------------------------------------------
# DB 연결 의존성 분리
# ---------------------------------------------------------------------
# 23. DB_URL이 없어도 import할 수 있고, import만으로는 DB에 연결하지 않음
def test_import_without_db_url():
    env = {k: v for k, v in os.environ.items() if k != "DB_URL"}
    code = (
        "import sys, collector.asset_collector; "
        "assert 'db.connection' not in sys.modules, 'db.connection이 import 시점에 불려옴'; "
        "assert 'FinanceDataReader' not in sys.modules, 'FinanceDataReader가 import 시점에 불려옴'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
