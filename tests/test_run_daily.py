import subprocess
import sys
import types
from datetime import date
 
import pandas as pd
import pytest
 
import db.risk_writer as rw
import scheduler.run_daily as rd
 
TODAY = date(2026, 12, 4)
 
 
def series(dates, values):
    return pd.Series(values, index=pd.to_datetime(dates))
 
 
@pytest.fixture
def fake(monkeypatch):
    """수집기, 계산 함수, DB를 모두 가짜로 바꾼다. 호출 기록을 calls에 남긴다."""
    calls = {"collect": 0, "run_update": 0, "calc_risk": 0, "score_assets": [],
             "save_market": [], "save_asset": 0}
    state = {"collect_ok": True, "update_ok": True, "calc_error": None}
 
    def collect(years, full):
        calls["collect"] += 1
        return state["collect_ok"]
 
    def run_update(years, full):
        calls["run_update"] += 1
        return state["update_ok"]
 
    def calc_risk(close, fx):
        calls["calc_risk"] += 1
        if state["calc_error"]:
            raise state["calc_error"]
        return pd.DataFrame({"score": [50.0]}, index=pd.to_datetime(["2026-12-03"]))
 
    def score_assets(prices, assets, as_of, asset_type):
        calls["score_assets"].append((asset_type, pd.Timestamp(as_of).date()))
        return pd.DataFrame({"ticker": ["X"], "score": [10.0]})
 
    def fake_module(name, **attrs):
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
 
    fake_module("collector.market_collector", collect=collect, DEFAULT_YEARS=5)
    fake_module("collector.asset_collector", run_update=run_update)
    fake_module("backend.analysis.market_risk", calc_risk=calc_risk)
    fake_module("backend.analysis.asset_risk", score_assets=score_assets)
 
    def save_market(result, since=None):
        calls["save_market"].append(since)
        return len(result)
 
    def save_asset(result):
        calls["save_asset"] += 1
        return len(result)
 
    monkeypatch.setattr(rw, "save_market_risk", save_market)
    monkeypatch.setattr(rw, "save_asset_risk", save_asset)
 
    price_dates = ["2026-11-20", "2026-11-26", "2026-12-01", "2026-12-03"]
 
    def load_close(tickers, start=None):
        return {t: series(price_dates, [1.0] * 4) for t in tickers}
 
    def load_assets(asset_type):
        return pd.DataFrame({"ticker": ["A", "B"], "name": ["a", "b"], "type": [asset_type] * 2})
 
    monkeypatch.setattr(rd, "load_close", load_close)
    monkeypatch.setattr(rd, "load_assets", load_assets)
    return calls, state
 
 
def test_all_steps_success(fake):
    calls, _ = fake
    assert rd.run(5, today=TODAY) is True
    assert calls["collect"] == 1 and calls["run_update"] == 1
    assert calls["calc_risk"] == 1
    assert calls["save_market"] == [date(2026, 11, 27)]     # 최근 7일만 저장
    assert calls["save_asset"] == len(calls["score_assets"])
 
 
def test_asset_dates_only_recent(fake):
    calls, _ = fake
    rd.run(5, today=TODAY)
    # 11-27 이후 거래일(12-01, 12-03)만, ETF·주식 각각
    assert calls["score_assets"] == [
        ("etf", date(2026, 12, 1)), ("etf", date(2026, 12, 3)),
        ("stock", date(2026, 12, 1)), ("stock", date(2026, 12, 3)),
    ]
 
 
def test_full_saves_market_whole_period(fake):
    calls, _ = fake
    rd.run(5, full=True, today=TODAY)
    assert calls["save_market"] == [None]
    assert len(calls["score_assets"]) == 8                  # 1년 안의 4일 × 2유형
 
 
def test_collect_failure_still_calculates(fake):
    calls, state = fake
    state["update_ok"] = False
    assert rd.run(5, today=TODAY) is False
    assert calls["calc_risk"] == 1
    assert calls["save_asset"] > 0
 
 
def test_market_error_does_not_stop_asset_step(fake):
    calls, state = fake
    state["calc_error"] = RuntimeError("계산 실패")
    assert rd.run(5, today=TODAY) is False
    assert calls["save_market"] == []
    assert calls["save_asset"] > 0
 
 
def test_skip_collect(fake):
    calls, _ = fake
    assert rd.run(5, skip_collect=True, today=TODAY) is True
    assert calls["collect"] == 0 and calls["run_update"] == 0
 
 
def test_missing_market_prices_fails(fake, monkeypatch):
    calls, _ = fake
    monkeypatch.setattr(rd, "load_close", lambda tickers, start=None: {})
    assert rd.step_market_risk(None) is False
    assert calls["calc_risk"] == 0
 
 
def test_lock_prevents_double_run(tmp_path):
    path = tmp_path / "run.lock"
    first = rd.acquire_lock(path)
    assert first is not None
    assert rd.acquire_lock(path) is None
    first.close()
    second = rd.acquire_lock(path)
    assert second is not None
    second.close()
 
 
def test_main_skips_when_locked(fake, monkeypatch, tmp_path):
    path = tmp_path / "run.lock"
    monkeypatch.setattr(rd, "LOCK_PATH", path)
    holder = rd.acquire_lock(path)          # 다른 실행이 잡고 있는 상태
    calls, _ = fake
    assert rd.main(["--skip-collect"]) == 0
    assert calls["calc_risk"] == 0
    holder.close()
 
 
def test_main_exit_codes(fake, monkeypatch, tmp_path):
    calls, state = fake
    monkeypatch.setattr(rd, "LOCK_PATH", tmp_path / "run.lock")
    assert rd.main(["--skip-collect"]) == 0
    state["calc_error"] = RuntimeError("x")
    assert rd.main(["--skip-collect"]) == 1
 
 
def test_import_without_db_url():
    code = (
        "import os, sys; os.environ.pop('DB_URL', None);"
        "import scheduler.run_daily;"
        "assert 'db.connection' not in sys.modules;"
        "assert 'collector.asset_collector' not in sys.modules"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
