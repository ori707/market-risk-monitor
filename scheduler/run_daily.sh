#!/usr/bin/env bash
# cron에서 부르는 일일 갱신 실행 스크립트 (#15)
# 저장소 위치가 달라도 동작하도록 이 파일 기준으로 이동한다.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
exec venv/bin/python -m scheduler.run_daily "$@" >> logs/run_daily.log 2>&1

