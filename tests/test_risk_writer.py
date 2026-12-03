import subprocess
import sys
from datetime import date
 
import numpy as np
import pandas as pd
import pytest
 
import db.risk_writer as rw
 
 
def fake_market_result():
    """calc_risk 결과와 같은 모양: 날짜 인덱스, 원본 지표 + _score 컬럼."""
    idx = pd.to_datetime(["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02"])
    return pd.DataFrame(
        {
            "close": [2500.0, 2510.0, 2490.0, 2480.0],
            "exchange_rate": [1390.0, 1392.0, 1395.0, 1400.0],
            "volatility": [0.18, 0.19, 0.2, 0.21],          # 원본 지표 (저장 안 함)
            "drawdown": [-0.05, -0.04, -0.06, -0.07],
            "ma_deviation": [0.01, 0.02, -0.01, -0.02],
            "fx_change": [0.01, 0.01, 0.02, 0.03],
            "volatility_score": [np.nan, 60.123, 70.0, 80.555],
            "drawdown_score": [np.nan, 50.0, 55.0, 65.0],
            "ma_deviation_score": [np.nan, 40.0, 45.0, 50.0],
            "fx_change_score": [np.nan, 30.0, np.nan, 90.0],
            "score": [np.nan, 49.876, 57.5, 70.004],
            "level": [None, "보통", "주의", "주의"],
        },
        index=idx,
    )
 
 
def fake_asset_result():
    """score_assets 결과와 같은 모양: ticker, date 컬럼, fx 없음."""
    return pd.DataFrame(
        {
            "ticker": ["005930", "000660"],
            "name": ["삼성전자", "SK하이닉스"],
            "type": ["stock", "stock"],
            "date": pd.to_datetime(["2026-12-02", "2026-12-02"]),
            "volatility": [0.3, 0.4],
            "drawdown": [-0.1, -0.2],
            "ma_deviation": [0.0, -0.1],
            "volatility_score": [0.0, 100.0],
            "drawdown_score": [0.0, 100.0],
            "ma_deviation_score": [0.0, 100.0],
            "score": [0.0, 100.0],
            "level": ["안전", "위험"],
        }
    )
 
 
# ---------- 컬럼 매핑 ----------
 
def test_market_mapping():
    frame = rw.to_risk_frame(fake_market_result(), ticker="KS11")
 
    assert list(frame.columns) == rw.RISK_COLUMNS
    assert (frame["ticker"] == "KS11").all()
    first = frame.iloc[0]
    assert first["date"] == date(2026, 11, 30)
    assert first["volatility"] == 60.12          # volatility_score, 반올림
    assert first["ma_gap"] == 40.0               # ma_deviation_score
    assert first["fx"] == 30.0                   # fx_change_score
    assert first["score"] == 49.88
    assert first["level"] == "보통"
 
 
def test_market_raw_indicators_not_saved():
    frame = rw.to_risk_frame(fake_market_result(), ticker="KS11")
    # 원본 지표 0.19가 아니라 점수 60.12가 들어가야 한다
    assert frame.iloc[0]["volatility"] == 60.12
    assert "close" not in frame.columns
    assert "exchange_rate" not in frame.columns
 
 
def test_rows_without_score_dropped():
    frame = rw.to_risk_frame(fake_market_result(), ticker="KS11")
    assert len(frame) == 3
    assert date(2026, 11, 27) not in set(frame["date"])
 
 
def test_missing_sub_score_becomes_null():
    frame = rw.to_risk_frame(fake_market_result(), ticker="KS11")
    records = rw.to_records(frame)
    dec1 = next(r for r in records if r["date"] == date(2026, 12, 1))
    assert dec1["fx"] is None
 
 
def test_asset_mapping_fx_null():
    frame = rw.to_risk_frame(fake_asset_result())
    records = rw.to_records(frame)
 
    assert [r["ticker"] for r in records] == ["000660", "005930"]
    assert all(r["fx"] is None for r in records)
    assert all(r["date"] == date(2026, 12, 2) for r in records)
    assert records[0]["level"] == "위험"
 
 
def test_since_filter():
    frame = rw.to_risk_frame(fake_market_result(), ticker="KS11", since="2026-12-01")
    assert list(frame["date"]) == [date(2026, 12, 1), date(2026, 12, 2)]
 
 
def test_ticker_required_when_missing():
    with pytest.raises(ValueError):
        rw.to_risk_frame(fake_market_result())
 
 
def test_empty_result():
    frame = rw.to_risk_frame(pd.DataFrame())
    assert frame.empty
    assert list(frame.columns) == rw.RISK_COLUMNS
 
 
# ---------- 저장 ----------
 
class FakeConn:
    def __init__(self, log):
        self.log = log
 
    def execute(self, sql, params):
        self.log.append((str(sql), params))
 
    def __enter__(self):
        return self
 
    def __exit__(self, *exc):
        return False
 
 
class FakeEngine:
    def __init__(self):
        self.log = []
 
    def begin(self):
        return FakeConn(self.log)
 
 
def test_save_market_risk_upserts(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(rw, "_get_engine", lambda: engine)
 
    saved = rw.save_market_risk(fake_market_result())
 
    assert saved == 3
    sql, params = engine.log[0]
    assert "ON DUPLICATE KEY UPDATE" in sql
    assert params[0]["ticker"] == "KS11"
    assert set(params[0]) == set(rw.RISK_COLUMNS)
 
 
def test_save_empty_does_not_touch_db(monkeypatch):
    def fail():
        raise AssertionError("DB에 접근하면 안 됨")
 
    monkeypatch.setattr(rw, "_get_engine", fail)
    assert rw.save_risk(rw.to_risk_frame(pd.DataFrame())) == 0
 
 
def test_import_without_db_url():
    code = (
        "import os, sys; os.environ.pop('DB_URL', None);"
        "import db.risk_writer;"
        "assert 'db.connection' not in sys.modules"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
