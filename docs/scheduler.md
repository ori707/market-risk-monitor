# 자동 갱신 설정 (#15)

매일 아침 **수집 → 위험도 계산 → risk_score 저장**을 한 번에 실행합니다.

## 흐름

| 단계 | 하는 일 | 사용하는 코드 |
|---|---|---|
| 1. 수집 | 시장 지표 4종, 등록된 ETF·주식 종가를 최근 7일부터 다시 받아 upsert | #3 `collector.market_collector.collect`, #4 `collector.asset_collector.run_update` |
| 2. 시장 위험도 | KS11 + USD/KRW로 시장 종합 위험도 계산 → `risk_score`(ticker `KS11`) 저장 | #5 `calc_risk` |
| 3. 종목 위험도 | 날짜마다 같은 유형(ETF끼리, 주식끼리) 비교 → `risk_score` 저장 | #6 `score_assets` |

- 한 단계가 실패해도 다음 단계는 계속합니다. 하나라도 실패하면 종료 코드 1.
- 같은 (ticker, date)는 덮어쓰므로(upsert) 여러 번 실행해도 중복이 생기지 않습니다.
- 이미 실행 중이면(잠금 파일 `/tmp/market-risk-monitor.lock`) 새 실행은 건너뜁니다.
- 평소에는 최근 7일만 다시 계산합니다. 장중에 받은 미확정 종가도 다음 실행 때 확정값으로 바뀝니다.

계산 결과 → `risk_score` 컬럼 매핑 (`db/risk_writer.py`)

| risk_score | 시장 종합 (`calc_risk`) | ETF·주식 (`score_assets`) |
|---|---|---|
| ticker | `KS11` 고정 | `ticker` |
| date | 인덱스 | `date` |
| volatility | `volatility_score` | `volatility_score` |
| drawdown | `drawdown_score` | `drawdown_score` |
| ma_gap | `ma_deviation_score` | `ma_deviation_score` |
| fx | `fx_change_score` | NULL |
| score / level | `score`(소수 2자리) / `level` | 같음 |

점수(`score`)가 없는 행은 저장하지 않습니다.

## 수동 실행

저장소 폴더에서 venv를 켠 상태로 실행합니다.

```bash
python -m scheduler.run_daily                 # 평소 (최근 7일)
python -m scheduler.run_daily --full          # 처음 1회: 시장 전체 기간, 종목 최근 1년
python -m scheduler.run_daily --skip-collect  # 수집 없이 계산·저장만
python -m scheduler.run_daily --days 30       # 최근 30일 다시 계산
```

확인:

```sql
SELECT ticker, COUNT(*), MIN(date), MAX(date) FROM risk_score GROUP BY ticker LIMIT 10;
SELECT ticker, date, score, level FROM risk_score WHERE ticker = 'KS11' ORDER BY date DESC LIMIT 5;
```

## cron 등록

국내 장(15:30)과 미국 장(한국 시간 06:00 전후)이 모두 끝난 **매일 오전 7시(KST)** 에 실행합니다.

1. 실행 권한 확인 (처음 한 번)

   ```bash
   chmod +x scheduler/run_daily.sh
   ```

2. 시간대 확인: `timedatectl`의 Time zone이 `Asia/Seoul`이어야 아래 시간이 KST입니다.

3. crontab 열기

   ```bash
   crontab -e
   ```

4. 맨 아래에 한 줄 추가 (경로는 본인 저장소 위치로)

   ```
   0 7 * * * /home/<사용자>/market-risk-monitor/scheduler/run_daily.sh
   ```

5. 등록 확인

   ```bash
   crontab -l
   ```

- 로그: `logs/run_daily.log` (Git에 올라가지 않음)
- 확인: `tail -n 30 logs/run_daily.log`
- 해제: `crontab -e`에서 그 줄 삭제
- 컴퓨터(VM)가 꺼져 있으면 그 시간 실행은 건너뜁니다. 다음 실행 때 최근 7일을 다시 받으므로 하루 이틀 빠져도 자동으로 채워집니다.
