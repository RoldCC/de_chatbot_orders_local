# 01_infra — Context

## Purpose

This layer owns all infrastructure orchestration. It defines how services start, talk to each other, and are exposed to the network. No business logic lives here.

---

## What this layer does

- Runs all services via Docker Compose (Nginx, FastAPI, Redis, PostgreSQL, Streamlit).
- Nginx is the only service exposed to the public internet — all other services communicate on an internal Docker network.
- Nginx handles WebSocket upgrade headers required for Telegram's persistent connections.
- Environment variables are injected from `.env` at the project root — never hardcoded here.

---

## Design Decisions

**Why Docker Compose and not bare processes?**
Environment parity. The same `docker compose up` command works identically on a local laptop and the production VPS in Costa Rica. No "works on my machine" issues.

**Why Nginx and not exposing FastAPI directly?**
FastAPI (uvicorn) is not a production-grade edge server. Nginx handles TLS termination, WebSocket upgrade, connection queuing, and load balancing across FastAPI instances. FastAPI stays internal.

**Why only 1 FastAPI instance to start?**
The business starts small. One async FastAPI instance handles 100–200 concurrent WebSocket connections — more than enough for initial volume. Scaling is a single command: `docker compose up --scale fastapi=3`. No architectural change needed.

**Why are PostgreSQL and Redis not exposed externally?**
Security. Neither service should be reachable from outside the Docker network. Nginx routes only HTTP/WebSocket traffic. DB access is internal only.

---

## Services

| Service | Internal port | External port | Notes |
|---------|--------------|---------------|-------|
| nginx | 80, 443 | 80, 443 | Only public-facing service |
| agent | 8000 | — | FastAPI + Telegram bot + LLM |
| postgres | 5432 | — | Internal only |
| redis | 6379 | — | Internal only; AOF persistence enabled |
| admin | 8501 | — | Streamlit; proxied via Nginx, auth required |
| monitor | — | — | Health-poller; sends Telegram alerts to owner |
| postgres-backup | — | — | Nightly pg_dump via supercronic; 7-day retention |

---

## Files in this folder

| File | Purpose |
|------|---------|
| `docker-compose.yml` | Service definitions, volumes, networks, health checks |
| `nginx.conf` | Reverse proxy, WebSocket upgrade, TLS; upstreams: agent, admin |
| `Dockerfile` | Legacy single-container build (superseded by split Dockerfiles) |
| `Dockerfile.agent` | Agent container: FastAPI + Telegram bot + LLM + spaCy model |
| `Dockerfile.admin` | Admin container: Streamlit only; no DB creds, no encryption key |
| `Dockerfile.monitor` | Monitor container: health poller + Telegram alerting |
| `Dockerfile.backup` | Backup container: postgres:16-alpine + supercronic |
| `backup.sh` | pg_dump script with `BACKUP_RETENTION_DAYS` pruning |
| `backup_cron` | Supercronic crontab: runs backup.sh at 08:00 daily |

---

## Key constraints (from CLAUDE_LAW.md)

- `.env` is never copied into the Docker image. It is mounted at runtime only.
- Docker volumes `postgres_data` and `redis_data` are persistent and excluded from git.
- Nginx must include `proxy_set_header Upgrade` and `Connection "upgrade"` for WebSocket support.
- Streamlit must be behind Nginx with authentication — never exposed directly.

---

## Security constraints

- `admin` service receives only 6 explicit env vars: `AGENT_URL`, `ADMIN_PASSWORD`, `ADMIN_SECRET`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID`, `LOW_STOCK_THRESHOLD`. `ENCRYPTION_KEY` and all `POSTGRES_*` vars are absent from the admin container.
- All admin→agent HTTP calls use `X-Admin-Secret` header for authorization.
- Supercronic binary in `Dockerfile.backup` is linux/amd64 — must swap to arm64 for M1/M2 Mac or arm VPS.

## Tasks for this layer

- [x] Write `docker-compose.yml` with all 7 services, internal network, named volumes, health checks.
- [x] Write `nginx.conf` with WebSocket upgrade config and Streamlit proxy (upstreams: agent, admin).
- [x] Write split Dockerfiles: Dockerfile.agent, Dockerfile.admin, Dockerfile.monitor, Dockerfile.backup.
- [x] Write `backup.sh` and `backup_cron` for nightly pg_dump with retention pruning.
- [ ] Verify all services start cleanly with `docker compose up`.
- [ ] Verify Nginx correctly upgrades WebSocket connections.
- [ ] Verify PostgreSQL and Redis are NOT reachable from outside the Docker network.
- [ ] Swap supercronic binary to arm64 if deploying to arm VPS or M1/M2 Mac.
