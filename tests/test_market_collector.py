"""
시장 지표 수집 모듈 단위 테스트 (#3)

인터넷과 DB 없이 돌아간다. (.env의 DB_URL이 없어도 실행 가능)
실행: python -m pytest tests/test_market_collector.py -q
"""
import argparse
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import collector.market_collector as mc
from collector.market_collector import clean_close, decide_start, positive_int

TODAY = date(2026, 12, 2)
REPO_ROOT = Path(__file__).resolve().parents[1]


def make_raw(dates, closes):
    """FinanceDataReader가 돌려주는 모양(Date 인덱스, Close 컬럼)의 가짜 데이터."""
    return pd.DataFrame(
        {"Open": closes, "Close": closes},
        index=pd.DatetimeIndex(pd.to_datetime(dates), name="Date"),
    )


# ---------------------------------------------------------------------
# 전처리
# ---------------------------------------------------------------------
# 1. 기본 형식
def test_clean_close_format():
    raw = make_raw(["2026-11-26", "2026-11-27"], [2600.5, 2640.0])
    df = clean_close(raw, "KS11", today=TODAY)

    assert list(df.columns) == ["ticker", "date", "close"]
    assert (df["ticker"] == "KS11").all()
    assert df["date"].tolist() == [date(2026, 11, 26), date(2026, 11, 27)]
    assert df["close"].tolist() == [2600.5, 2640.0]


# 2. 결측치·0 이하 값 제거 (앞 값으로 채우지 않음)
def test_clean_close_drops_missing_and_invalid():
    raw = make_raw(
        ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"],
        [2600.0, np.nan, 0.0, 2640.0],
    )
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 24), date(2026, 11, 27)]
    assert df["close"].notna().all()


# 3. 무한대(inf, -inf)와 숫자가 아닌 값 제거
def test_clean_close_drops_infinite_and_non_numeric():
    raw = make_raw(
        ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26"],
        [2600.0, np.inf, -np.inf, 2620.0],
    )
    raw["Close"] = raw["Close"].astype(object)
    raw.loc[raw.index[3], "Close"] = "N/A"
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 23)]
    assert np.isfinite(df["close"]).all()


# 4. 같은 날짜 중복 시 마지막 값, 날짜 오름차순
def test_clean_close_dedup_and_sort():
    raw = make_raw(
        ["2026-11-27", "2026-11-26", "2026-11-27"],
        [2630.0, 2600.0, 2640.0],
    )
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 26), date(2026, 11, 27)]
    assert df["close"].tolist() == [2600.0, 2640.0]


# 5. 오늘 이후 날짜 제거
def test_clean_close_drops_future_dates():
    raw = make_raw(["2026-12-01", "2026-12-03"], [2650.0, 2700.0])
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 12, 1)]


# 6. 시간대가 붙은 날짜도 처리
def test_clean_close_timezone():
    raw = make_raw(["2026-11-27"], [20.5])
    raw.index = raw.index.tz_localize("America/New_York")
    df = clean_close(raw, "VIX", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 27)]


# 7. 빈 결과
def test_clean_close_empty():
    df = clean_close(pd.DataFrame(), "KS11", today=TODAY)

    assert df.empty
    assert list(df.columns) == ["ticker", "date", "close"]


# ---------------------------------------------------------------------
# 수집 기간
# ---------------------------------------------------------------------
# 8. 처음이면 N년 전부터 (기본 5년)
def test_decide_start_first_run_default_5_years():
    assert mc.DEFAULT_YEARS == 5
    assert decide_start(None, today=TODAY) == date(2021, 12, 3)


# 9. 저장된 데이터가 있으면 마지막 저장일 7일 전부터
def test_decide_start_incremental():
    assert decide_start(date(2026, 11, 27), today=TODAY) == date(2026, 11, 20)


# 10. --full이면 저장 여부와 관계없이 N년 전부터
def test_decide_start_full():
    assert decide_start(date(2026, 11, 27), years=3, full=True, today=TODAY) == date(2023, 12, 3)


# 11. years가 1보다 작으면 오류
@pytest.mark.parametrize("years", [0, -1])
def test_decide_start_invalid_years(years):
    with pytest.raises(ValueError):
        decide_start(None, years=years, today=TODAY)


# 12. --years 인자 검사
def test_positive_int_valid():
    assert positive_int("5") == 5


@pytest.mark.parametrize("value", ["0", "-3", "abc", "2.5"])
def test_positive_int_invalid(value):
    with pytest.raises(argparse.ArgumentTypeError):
        positive_int(value)


# ---------------------------------------------------------------------
# 수집 흐름 (DB·인터넷 대신 가짜 함수 사용)
# ---------------------------------------------------------------------
@pytest.fixture
def fake_db(monkeypatch):
    """get_index_tickers, get_last_date, fetch_close, save를 가짜로 바꾼다."""
    state = {"saved": [], "last_date": {}, "responses": {}}
    monkeypatch.setattr(mc, "get_index_tickers", lambda: list(state["responses"]))
    monkeypatch.setattr(mc, "get_last_date", lambda t: state["last_date"].get(t))

    def fake_fetch(ticker, start):
        response = state["responses"][ticker]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(mc, "fetch_close", fake_fetch)
    monkeypatch.setattr(mc, "save", lambda df: state["saved"].append(df["ticker"].iloc[0]) or len(df))
    return state


def ok_df(ticker):
    return clean_close(make_raw(["2026-11-27"], [100.0]), ticker, today=TODAY)


# 13. 이미 데이터가 있는 종목도 빈 응답이면 실패로 판단
def test_empty_response_for_existing_ticker_is_failure(fake_db):
    empty = pd.DataFrame(columns=["ticker", "date", "close"])
    fake_db["responses"] = {"KS11": empty, "VIX": ok_df("VIX")}
    fake_db["last_date"] = {"KS11": date(2026, 11, 27)}

    assert mc.collect() is False
    assert fake_db["saved"] == ["VIX"]   # 다른 종목은 계속 저장


# 14. 처음 수집인데 빈 응답이어도 실패
def test_empty_response_first_run_is_failure(fake_db):
    fake_db["responses"] = {"KS11": pd.DataFrame(columns=["ticker", "date", "close"])}

    assert mc.collect() is False


# 15. 한 종목에서 예외가 나도 나머지는 계속 수집하고 실패로 보고
def test_exception_does_not_stop_others(fake_db):
    fake_db["responses"] = {"IXIC": RuntimeError("network"), "KS11": ok_df("KS11")}

    assert mc.collect() is False
    assert fake_db["saved"] == ["KS11"]


# 16. 모두 성공하면 True
def test_all_success(fake_db):
    fake_db["responses"] = {"KS11": ok_df("KS11"), "VIX": ok_df("VIX")}

    assert mc.collect() is True
    assert fake_db["saved"] == ["KS11", "VIX"]


# ---------------------------------------------------------------------
# DB 연결 의존성 분리
# ---------------------------------------------------------------------
# 17. DB_URL이 없어도 모듈을 import할 수 있고, import만으로는 DB에 연결하지 않음
def test_import_without_db_url():
    env = {k: v for k, v in os.environ.items() if k != "DB_URL"}
    code = (
        "import sys, collector.market_collector; "
        "assert 'db.connection' not in sys.modules, 'db.connection이 import 시점에 불려옴'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
