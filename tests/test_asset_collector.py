"""
ETF·개별 주식 후보 선정 단위 테스트 (#4)

인터넷·DB 없이 후보 필터링 규칙만 검사한다.
실행: python -m pytest tests/test_asset_collector.py -q
"""
import pandas as pd
import pytest

from collector.asset_collector import etf_candidates, stock_candidates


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
