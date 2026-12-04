"""위험도 계산 결과를 risk_score 테이블에 저장한다 (#15).

- 시장 종합: backend.analysis.market_risk.calc_risk 결과 (날짜 인덱스, ticker 없음)
- ETF·주식: backend.analysis.asset_risk.score_assets 결과 (ticker, date 컬럼)

두 결과의 컬럼 이름을 risk_score 컬럼에 맞추고, 같은 (ticker, date)는 덮어쓴다.
"""
import numpy as np
import pandas as pd

MARKET_TICKER = "KS11"

RISK_COLUMNS = ["ticker", "date", "volatility", "drawdown", "ma_gap", "fx", "score", "level"]
NUMBER_COLUMNS = ["volatility", "drawdown", "ma_gap", "fx", "score"]

# 계산 결과 컬럼 → risk_score 컬럼 (원본 지표가 아니라 0~100 점수만 저장)
SCORE_COLUMN_MAP = {
    "volatility_score": "volatility",
    "drawdown_score": "drawdown",
    "ma_deviation_score": "ma_gap",
    "fx_change_score": "fx",
    "score": "score",
    "level": "level",
}

UPSERT_RISK_SQL = """
INSERT INTO risk_score (ticker, date, volatility, drawdown, ma_gap, fx, score, level)
VALUES (:ticker, :date, :volatility, :drawdown, :ma_gap, :fx, :score, :level) AS new
ON DUPLICATE KEY UPDATE
    volatility = new.volatility,
    drawdown = new.drawdown,
    ma_gap = new.ma_gap,
    fx = new.fx,
    score = new.score,
    level = new.level
"""


def _get_engine():
    from db.connection import engine
    return engine


def to_risk_frame(result, ticker=None, since=None):
    """계산 결과를 risk_score 모양의 DataFrame으로 바꾼다.

    result: calc_risk 또는 score_assets 결과
    ticker: 결과에 ticker 컬럼이 없을 때 넣을 값 (시장 종합은 "KS11")
    since:  이 날짜 이후 행만 남긴다 (None이면 전체)
    """
    if result is None or len(result) == 0:
        return pd.DataFrame(columns=RISK_COLUMNS)

    if "date" in result.columns:
        dates = result["date"]
    else:
        dates = pd.Series(result.index, index=result.index)

    if "ticker" in result.columns:
        tickers = result["ticker"]
    elif ticker is not None:
        tickers = pd.Series(ticker, index=result.index)
    else:
        raise ValueError("결과에 ticker 컬럼이 없으면 ticker 인자를 넘겨야 합니다.")

    # 원본 지표(volatility 등)와 이름이 겹치지 않도록 필요한 컬럼만 새로 만든다
    frame = pd.DataFrame({"ticker": tickers.to_numpy(), "date": dates.to_numpy()})
    for source, target in SCORE_COLUMN_MAP.items():
        frame[target] = result[source].to_numpy() if source in result.columns else np.nan

    frame["date"] = pd.to_datetime(frame["date"]).dt.tz_localize(None).dt.date
    frame[NUMBER_COLUMNS] = (
        frame[NUMBER_COLUMNS].astype(float).replace([np.inf, -np.inf], np.nan).round(2)
    )
    frame = frame.dropna(subset=["score"])

    if since is not None:
        frame = frame[frame["date"] >= pd.Timestamp(since).date()]

    return frame[RISK_COLUMNS].sort_values(["ticker", "date"]).reset_index(drop=True)


def to_records(frame):
    """DB에 넣을 dict 목록으로 바꾼다. NaN은 None(NULL)로."""
    clean = frame.astype(object).where(frame.notna(), None)
    return clean.to_dict("records")


def save_risk(frame):
    """risk_score에 upsert하고 저장한 행 수를 돌려준다."""
    if frame is None or len(frame) == 0:
        return 0
    from sqlalchemy import text

    records = to_records(frame)
    with _get_engine().begin() as conn:
        conn.execute(text(UPSERT_RISK_SQL), records)
    return len(records)


def save_market_risk(result, since=None):
    """calc_risk 결과를 KS11 시장 종합 위험도로 저장한다."""
    return save_risk(to_risk_frame(result, ticker=MARKET_TICKER, since=since))


def save_asset_risk(result):
    """score_assets 결과(ETF 또는 주식 한 유형, 하루치)를 저장한다."""
    return save_risk(to_risk_frame(result))
