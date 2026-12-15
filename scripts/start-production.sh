#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

export ENVIRONMENT="${ENVIRONMENT:-production}"
export LIVE_TRADING_ENABLED="${LIVE_TRADING_ENABLED:-false}"
export LIVE_AUTO_TRADING_ENABLED="${LIVE_AUTO_TRADING_ENABLED:-false}"
export AUTO_TRADING_ENABLED="${AUTO_TRADING_ENABLED:-true}"
export KILL_SWITCH_ENABLED="${KILL_SWITCH_ENABLED:-false}"
export MAX_AUTO_NOTIONAL_USD="${MAX_AUTO_NOTIONAL_USD:-50}"
export MAX_AUTO_POSITIONS="${MAX_AUTO_POSITIONS:-2}"
export MAX_AUTO_LEVERAGE="${MAX_AUTO_LEVERAGE:-3}"

if [ ! -d dashboard/node_modules ]; then
  (cd dashboard && npm ci)
fi

uv sync --extra dev
mkdir -p logs pids
FRONTEND_LOG="$PWD/logs/frontend-5173.log"

uv run uvicorn app.main:app --host 0.0.0.0 --port 41000 --strict-port > logs/api-41000.log 2>&1 &
API_PID=$!
uv run uvicorn app.main:app --host 0.0.0.0 --port 41010 --strict-port > logs/paper-api-41010.log 2>&1 &
PAPER_PID=$!
(cd dashboard && npm run preview -- --host 0.0.0.0 --port 5173 --strictPort) > "$FRONTEND_LOG" 2>&1 &
FRONTEND_PID=$!

printf '%s\n' "$API_PID" > pids/api-41000.pid
printf '%s\n' "$PAPER_PID" > pids/paper-api-41010.pid
printf '%s\n' "$FRONTEND_PID" > pids/frontend-5173.pid

trap 'kill "$API_PID" "$PAPER_PID" "$FRONTEND_PID" 2>/dev/null || true' INT TERM
wait "$API_PID"
