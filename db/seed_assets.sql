-- =====================================================================
-- 개발·테스트용 분석 대상 종목 (#1)
-- ---------------------------------------------------------------------
-- ETF 10개, 개별 주식 10개 (2026-12-02 FinanceDataReader 목록으로 코드·이름 확인)
-- 069500(KODEX 200), 005930(삼성전자)은 schema.sql에서 이미 등록되어 여기서는 제외
-- 매일 TOP 10 추천을 위한 후보군 확대(30~50개)는 #4에서 진행
--
-- 적용 방법 (schema.sql 적용 후 한 번만 실행)
--   mysql -u risk -p stock_risk < db/seed_assets.sql
-- =====================================================================

INSERT INTO assets (ticker, symbol, name, type, market, unit) VALUES
  -- ETF: 국내 주식형
  ('102110', NULL, 'TIGER 200',             'etf',   'KRX',   'KRW'),
  ('229200', NULL, 'KODEX 코스닥150',        'etf',   'KRX',   'KRW'),
  -- ETF: 해외 주식형
  ('360750', NULL, 'TIGER 미국S&P500',       'etf',   'KRX',   'KRW'),
  ('133690', NULL, 'TIGER 미국나스닥100',     'etf',   'KRX',   'KRW'),
  -- ETF: 채권·금 (저위험 후보)
  ('114260', NULL, 'KODEX 국고채3년',        'etf',   'KRX',   'KRW'),
  ('153130', NULL, 'KODEX 단기채권',         'etf',   'KRX',   'KRW'),
  ('132030', NULL, 'KODEX 골드선물(H)',      'etf',   'KRX',   'KRW'),
  -- ETF: 레버리지·인버스 (고위험 후보)
  ('122630', NULL, 'KODEX 레버리지',         'etf',   'KRX',   'KRW'),
  ('252670', NULL, 'KODEX 200선물인버스2X',  'etf',   'KRX',   'KRW'),
  -- 개별 주식: 코스피 대형주
  ('000660', NULL, 'SK하이닉스',             'stock', 'KOSPI', 'KRW'),
  ('373220', NULL, 'LG에너지솔루션',         'stock', 'KOSPI', 'KRW'),
  ('207940', NULL, '삼성바이오로직스',       'stock', 'KOSPI', 'KRW'),
  ('005380', NULL, '현대차',                 'stock', 'KOSPI', 'KRW'),
  ('000270', NULL, '기아',                   'stock', 'KOSPI', 'KRW'),
  ('068270', NULL, '셀트리온',               'stock', 'KOSPI', 'KRW'),
  ('035420', NULL, 'NAVER',                  'stock', 'KOSPI', 'KRW'),
  ('005490', NULL, 'POSCO홀딩스',            'stock', 'KOSPI', 'KRW'),
  ('105560', NULL, 'KB금융',                 'stock', 'KOSPI', 'KRW');
