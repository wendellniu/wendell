# Deployment and operations runbook

## One-command local deployment

```bash
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
docker compose up --build -d
curl http://127.0.0.1:8000/health
open http://127.0.0.1:5173
```

Real credentials and `POSTGRES_PASSWORD` must come from the deployment platform's
secret store or an uncommitted `.env` file. Never bake API keys into images.

## Deployment gate

1. Run `uv run pytest`.
2. Run `cd dashboard && npm run build`.
3. Confirm `.env` contains no secrets in Git and no secret appears in logs.
4. Verify `MARKET_ADAPTER=mock` or another explicitly approved paper-mode adapter.
5. Start with paper trading enabled and keep the kill switch reachable in Dashboard.
6. Record the deployed commit SHA and image digests in the change ticket.

## Release and rollback

The backend and dashboard images are immutable. Roll back by redeploying the
previously recorded image digest:

```bash
docker compose pull
docker compose up -d --no-build --force-recreate backend dashboard
curl http://127.0.0.1:8000/health
```

If the release changes the database schema, stop automatic trading before applying
it, restore PostgreSQL from the latest verified backup if needed, then redeploy
the last compatible backend image.

## Monitoring and alerting

Probe `/health` every 15 seconds. Open alerts after three consecutive failures.
Collect and retain audit logs for every risk rejection and order state change.

| Alert | Threshold | Immediate action |
|---|---:|---|
| Backend unhealthy | 3 failures in 45s | Disable automatic trading, check logs, roll back if needed |
| Market feed stale | >180s without candles | Reject new opens, switch to a healthy adapter, investigate exchange |
| Message backlog | >500 pending events | Pause order submission, drain backlog, verify idempotency keys |
| Risk rejection spike | >10 in 5m | Inspect risk events and stop if rules or market data are abnormal |
| Error rate | >2% for 5m | Disable automatic trading and investigate |

When the exchange feed reconnects, verify candle timestamps, order reconciliation,
and position state before reopening automatic trading. Missing or stale data must
fail closed.

## Backup and recovery

- PostgreSQL: take a nightly encrypted logical backup plus WAL archiving, retain
  7 daily, 4 weekly, and 6 monthly copies, and verify one restore monthly.
- Redis: retain AOF snapshots hourly; this cache is rebuildable and is not the
  system of record.
- Backtest results and risk/order audit logs belong in PostgreSQL or encrypted
  object storage, never only in a container filesystem.
- Recovery time objective: 30 minutes. Recovery point objective: 15 minutes.

Restore drill:

```bash
docker compose stop backend
psql "$DATABASE_URL" < verified-backup.sql
docker compose start backend
curl http://127.0.0.1:8000/health
```

## Secret rotation

1. Disable automatic trading with the Dashboard kill switch.
2. Generate a new key and enable it in the secret store without logging the value.
3. Restart/redeploy the backend so only the new key is in memory.
4. Reconcile open orders and positions with the exchange.
5. Revoke the old key and record the rotation request ID and timestamp.

Never place credentials in repository files, images, container metadata, command
history, or application logs.
