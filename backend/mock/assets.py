STOCKS = [
    ("005930", "삼성전자"),
    ("000660", "SK하이닉스"),
    ("005380", "현대차"),
    ("000270", "기아"),
    ("035420", "NAVER"),
    ("035720", "카카오"),
    ("006400", "삼성SDI"),
    ("051910", "LG화학"),
    ("005490", "POSCO홀딩스"),
    ("068270", "셀트리온"),
]

ETFS = [
    ("069500", "KODEX 200"),
    ("102110", "TIGER 200"),
    ("229200", "KODEX 코스닥150"),
    ("133690", "TIGER 미국나스닥100"),
    ("360750", "TIGER 미국S&P500"),
    ("379800", "KODEX 미국S&P500"),
    ("114800", "KODEX 인버스"),
    ("122630", "KODEX 레버리지"),
    ("132030", "KODEX 골드선물(H)"),
    ("153130", "KODEX 단기채권"),
]

INDICES = [
    ("KS11", "KOSPI", "KOSPI"),
    ("IXIC", "NASDAQ", "NASDAQ"),
    ("USD/KRW", "원/달러 환율", "FX"),
    ("VIX", "VIX", "CBOE"),
]


MOCK_ASSETS = [
    {
        "ticker": ticker,
        "name": name,
        "type": "stock",
        "market": "KOSPI",
    }
    for ticker, name in STOCKS
] + [
    {
        "ticker": ticker,
        "name": name,
        "type": "etf",
        "market": "KRX",
    }
    for ticker, name in ETFS
] + [
    {
        "ticker": ticker,
        "name": name,
        "type": "index",
        "market": market,
    }
    for ticker, name, market in INDICES
]
