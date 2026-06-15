# de_chatbot_orders_local

AI-powered customer service agent for a 3D printing business. Clients interact via Telegram to consult materials, get quotations, place orders, and track delivery status. The agent is guided by a DeepSeek LLM and backed by PostgreSQL (transactional) and Redis (conversation history).

Payment is cash on delivery — entirely outside this system's scope.

---

## Quick Start

```bash
# 1. Clone the repo
git clone <repo-url>
cd de_chatbot_orders_local

# 2. Create and activate virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Fill in your values in .env

# 5. Start all services
cd 01_infra
docker compose up -d
```

---

## Architecture

```
Telegram ──► Nginx ──► FastAPI (WebSockets) ──► DeepSeek LLM
                              │
                    ┌─────────┴──────────┐
                 Redis                PostgreSQL
          (conversation history)   (orders, stock,
           TTL 24h, no PII)          customers)
```

## Folder Structure

| Folder | Purpose |
|--------|---------|
| `01_infra/` | Docker Compose, Nginx, environment |
| `02_db/` | PostgreSQL schema, migrations, seed data |
| `03_agent/` | FastAPI, WebSockets, LLM agent, privacy |
| `04_admin/` | Streamlit admin panel, Telegram notifications |

---

## Legal

This system processes personal data of Costa Rican citizens and is subject to **Ley 8968 de Protección de Datos Personales**. PRODHAB registration is required before production deployment. See `CLAUDE_LAW.md` section 6 for full privacy compliance details.
