"""
시장 지표 수집 모듈 단위 테스트 (#3)

인터넷과 DB 없이 돌아가는 부분(전처리, 수집 기간 결정)만 검사한다.
실행: python -m pytest tests/test_market_collector.py -q
"""
from datetime import date

import numpy as np
import pandas as pd

from collector.market_collector import clean_close, decide_start

TODAY = date(2026, 12, 2)


def make_raw(dates, closes):
    """FinanceDataReader가 돌려주는 모양(Date 인덱스, Close 컬럼)의 가짜 데이터."""
    return pd.DataFrame(
        {"Open": closes, "Close": closes},
        index=pd.DatetimeIndex(pd.to_datetime(dates), name="Date"),
    )


# 1. 전처리: 기본 형식
def test_clean_close_format():
    raw = make_raw(["2026-11-26", "2026-11-27"], [2600.5, 2640.0])
    df = clean_close(raw, "KS11", today=TODAY)

    assert list(df.columns) == ["ticker", "date", "close"]
    assert (df["ticker"] == "KS11").all()
    assert df["date"].tolist() == [date(2026, 11, 26), date(2026, 11, 27)]
    assert df["close"].tolist() == [2600.5, 2640.0]


# 2. 전처리: 결측치·잘못된 값 제거 (앞 값으로 채우지 않음)
def test_clean_close_drops_missing_and_invalid():
    raw = make_raw(
        ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"],
        [2600.0, np.nan, 0.0, 2640.0],
    )
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 24), date(2026, 11, 27)]
    assert df["close"].notna().all()


# 3. 전처리: 같은 날짜 중복 시 마지막 값, 날짜 오름차순
def test_clean_close_dedup_and_sort():
    raw = make_raw(
        ["2026-11-27", "2026-11-26", "2026-11-27"],
        [2630.0, 2600.0, 2640.0],
    )
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 26), date(2026, 11, 27)]
    assert df["close"].tolist() == [2600.0, 2640.0]


# 4. 전처리: 오늘 이후 날짜 제거
def test_clean_close_drops_future_dates():
    raw = make_raw(["2026-12-01", "2026-12-03"], [2650.0, 2700.0])
    df = clean_close(raw, "KS11", today=TODAY)

    assert df["date"].tolist() == [date(2026, 12, 1)]


# 5. 전처리: 시간대가 붙은 날짜도 처리
def test_clean_close_timezone():
    raw = make_raw(["2026-11-27"], [20.5])
    raw.index = raw.index.tz_localize("America/New_York")
    df = clean_close(raw, "VIX", today=TODAY)

    assert df["date"].tolist() == [date(2026, 11, 27)]


# 6. 전처리: 빈 결과
def test_clean_close_empty():
    df = clean_close(pd.DataFrame(), "KS11", today=TODAY)

    assert df.empty
    assert list(df.columns) == ["ticker", "date", "close"]


# 7. 수집 기간: 처음이면 N년 전부터
def test_decide_start_first_run():
    assert decide_start(None, years=3, today=TODAY) == date(2023, 12, 3)


# 8. 수집 기간: 저장된 데이터가 있으면 마지막 저장일 7일 전부터
def test_decide_start_incremental():
    assert decide_start(date(2026, 11, 27), today=TODAY) == date(2026, 11, 20)


# 9. 수집 기간: --full이면 저장 여부와 관계없이 N년 전부터
def test_decide_start_full():
    assert decide_start(date(2026, 11, 27), years=3, full=True, today=TODAY) == date(2023, 12, 3)
