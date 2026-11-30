CREATE TABLE assets (
  ticker VARCHAR(20) PRIMARY KEY,         -- FinanceDataReader 코드: KS11, IXIC, USD/KRW, VIX, 069500 …
  symbol VARCHAR(10) NULL UNIQUE,         -- index만: kospi, nasdaq, usdkrw, vix
  name   VARCHAR(50) NOT NULL,
  type   ENUM('index', 'etf', 'stock') NOT NULL,
  market VARCHAR(10) NOT NULL,            -- KOSPI, KOSDAQ, KRX, NASDAQ, FX, CBOE
  unit   VARCHAR(10) NOT NULL DEFAULT 'point'   -- point, KRW
);

CREATE TABLE market_daily (
  ticker VARCHAR(20) NOT NULL,
  date   DATE NOT NULL,
  close  DOUBLE NOT NULL,
  PRIMARY KEY (ticker, date),
  FOREIGN KEY (ticker) REFERENCES assets(ticker)
);

CREATE TABLE risk_score (
  ticker     VARCHAR(20) NOT NULL,
  date       DATE NOT NULL,
  volatility DOUBLE NULL,           -- 지표 점수 0~100
  drawdown   DOUBLE NULL,
  ma_gap     DOUBLE NULL,
  fx         DOUBLE NULL,           -- 시장 종합(KS11)만 값, 나머지 NULL
  score      DOUBLE NOT NULL,       -- 0~100, 소수점 2자리
  level      VARCHAR(10) NOT NULL,  -- 안전/보통/주의/위험
  PRIMARY KEY (ticker, date),
  FOREIGN KEY (ticker) REFERENCES assets(ticker)
);

-- 초기 데이터 
INSERT INTO assets VALUES
  ('KS11',    'kospi',  'KOSPI',       'index', 'KOSPI',  'point'),
  ('IXIC',    'nasdaq', 'NASDAQ',      'index', 'NASDAQ', 'point'),
  ('USD/KRW', 'usdkrw', '원/달러 환율', 'index', 'FX',     'KRW'),
  ('VIX',     'vix',    'VIX',         'index', 'CBOE',   'point'),
  ('069500',  NULL,     'KODEX 200',   'etf',   'KRX',    'KRW'),
  ('005930',  NULL,     '삼성전자',    'stock', 'KOSPI',  'KRW');
