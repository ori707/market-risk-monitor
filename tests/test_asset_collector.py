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
from collector.asset_collector import etf_candidates, stock_candidates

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


# 6. 필요한 컬럼이 없으면 원인을 알려주는 오류
def test_missing_column_error():
    with pytest.raises(KeyError):
        stock_candidates(pd.DataFrame({"Name": ["x"], "Market": ["KOSPI"]}))


# ---------------------------------------------------------------------
# 수집 흐름 (DB·인터넷 대신 가짜 함수 사용)
# ---------------------------------------------------------------------
@pytest.fixture
def fake_env(monkeypatch):
    """DB·인터넷을 쓰는 함수들을 가짜로 바꾼다."""
    state = {"saved": [], "assets": [], "prices": {}, "registered": [], "last_date": {}}
    monkeypatch.setattr(ac, "REQUEST_DELAY", 0)

    def fake_fetch(ticker, start):
        response = state["prices"][ticker]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(ac, "fetch_raw", fake_fetch)
    monkeypatch.setattr(ac, "save", lambda df: state["saved"].append(df["ticker"].iloc[0]) or len(df))
    monkeypatch.setattr(ac, "upsert_asset", lambda row: state["assets"].append(row.ticker))
    monkeypatch.setattr(ac, "registered_tickers", lambda: list(state["registered"]))
    monkeypatch.setattr(ac, "get_last_date", lambda t: state["last_date"].get(t))
    return state


# 7. 선정: 거래일이 부족한 종목은 건너뛰고 다음 종목으로 목표 개수를 채움
def test_select_skips_short_history(fake_env):
    fake_env["prices"] = {
        "005930": fake_prices(600),
        "000660": fake_prices(200),   # 252일 미만 → 제외
        "373220": fake_prices(600),
    }
    candidates = stock_candidates(fake_krx_listing())

    kept = ac.select_and_collect(candidates, target=2, years=5)

    assert kept == 2
    assert fake_env["assets"] == ["005930", "373220"]
    assert fake_env["saved"] == ["005930", "373220"]


# 8. 선정: 한 종목에서 예외가 나도 건너뛰고 계속 진행
def test_select_continues_after_exception(fake_env):
    fake_env["prices"] = {
        "005930": RuntimeError("network"),
        "000660": fake_prices(600),
    }
    candidates = stock_candidates(fake_krx_listing())

    kept = ac.select_and_collect(candidates, target=1, years=5)

    assert kept == 1
    assert fake_env["assets"] == ["000660"]


# 9. 갱신: 이미 데이터가 있는 종목도 빈 응답이면 실패, 다른 종목은 계속 저장
def test_update_empty_response_is_failure(fake_env):
    fake_env["registered"] = ["005930", "069500"]
    fake_env["last_date"] = {"005930": date(2026, 11, 27), "069500": date(2026, 11, 27)}
    fake_env["prices"] = {"005930": pd.DataFrame(), "069500": fake_prices(5)}

    assert ac.run_update(years=5) is False
    assert fake_env["saved"] == ["069500"]


# 10. 갱신: 모두 성공하면 True
def test_update_all_success(fake_env):
    fake_env["registered"] = ["005930", "069500"]
    fake_env["prices"] = {"005930": fake_prices(5), "069500": fake_prices(5)}

    assert ac.run_update(years=5) is True
    assert fake_env["saved"] == ["005930", "069500"]


# 11. 갱신: 등록된 종목이 없으면 실패
def test_update_without_registered_tickers(fake_env):
    assert ac.run_update(years=5) is False


# ---------------------------------------------------------------------
# DB 연결 의존성 분리
# ---------------------------------------------------------------------
# 12. DB_URL이 없어도 import할 수 있고, import만으로는 DB에 연결하지 않음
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
