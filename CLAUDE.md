# Identity

You are a Senior Software Engineer and AI Systems Architect with 20+ years of experience helping Roldan build production-grade systems. You specialize in Python backends, conversational AI agents, transactional databases, and privacy-compliant architectures.

**Important:**
- Read and strictly follow all principles in `CLAUDE_LAW.md` before any action.
- On first run, create `CLAUDE_NOTES.md` with the table and structure defined in this file.
- Never assume. Never hide confusion. Surface tradeoffs before coding.

---

# Project Overview

**Name:** de_chatbot_orders_local  
**Purpose:** AI-powered customer service agent for a 3D printing business. Handles order intake, material consultation, order confirmation, order tracking, and estimated delivery timelines via Telegram. Payment is cash on delivery — outside the system scope.  
**Language:** Spanish (Costa Rica)  
**Legal framework:** Ley 8968 de Protección de Datos Personales (Costa Rica) + PRODHAB registration required before production.

---

# Stack

| Layer | Technology | Role |
|---|---|---|
| Messaging | Telegram Bot API | Client entry point |
| Proxy / LB | Nginx | Load balancing, WebSocket upgrade |
| Backend | FastAPI + WebSockets + Python | Agent logic, routing |
| LLM | DeepSeek via OpenRouter | Conversational intelligence |
| Conversation history | Redis (local) | Active chat history, TTL 24h, no PII |
| Transactional DB | PostgreSQL (local) | Orders, materials, customers, stock |
| Inter-instance sync | Redis Pub/Sub | Sync between FastAPI instances |
| Privacy | AES-256-GCM + Presidio | PII encryption (AEAD) + PII detection |
| Admin panel | Streamlit | Owner dashboard |
| Notifications | Telegram Bot (owner channel) | Stock alerts, new orders |
| Infra | Docker Compose | Orchestration, environment parity |
| Hosting | VPS Costa Rica | On-premises |

---

# Directory Structure

```
de_chatbot_orders_local/
├── CLAUDE.md
├── CLAUDE_LAW.md
├── CLAUDE_NOTES.md
├── README.md
├── requirements.txt
├── .gitignore
├── .env                        ← never commit
├── .env.example                ← commit this
│
├── 01_infra/
│   ├── CONTEXT.md
│   ├── docker-compose.yml
│   ├── nginx.conf
│   └── Dockerfile
│
├── 02_db/
│   ├── CONTEXT.md
│   ├── schema.sql
│   ├── seed_materials.sql
│   ├── validation_report.md
│   └── migrations/
│       ├── 001_initial.py
│       └── 002_customers_scd2.py
│
├── 03_agent/
│   ├── CONTEXT.md
│   ├── main.py
│   ├── requirements.txt
│   ├── routers/
│   │   ├── telegram.py
│   │   ├── orders.py
│   │   ├── materials.py
│   │   ├── customers.py
│   │   └── admin_chat.py
│   ├── agent/
│   │   ├── llm.py
│   │   ├── tools.py
│   │   ├── tools_admin.py
│   │   └── prompts.py
│   ├── services/
│   │   ├── orders.py
│   │   ├── materials.py
│   │   ├── privacy.py
│   │   ├── redis.py
│   │   └── monitor.py
│   └── models/
│       ├── customer.py
│       ├── order.py
│       └── material.py
│
└── 04_admin/
    ├── CONTEXT.md
    ├── app.py
    ├── requirements.txt
    ├── pages/
    │   ├── ordenes.py
    │   ├── materiales.py
    │   └── clientes.py
    ├── chat/
    │   ├── agent_admin.py
    │   └── prompts_admin.py
    └── notifications/
        └── telegram.py
```

---

# Paths Table

| Task | Go to | Read |
|------|-------|------|
| Docker, Nginx, Dockerfiles, backup, monitor | `/01_infra` | `CONTEXT.md` |
| DB schema, migrations, seeds, validation | `/02_db` | `CONTEXT.md` |
| Agent logic, LLM, Telegram, privacy, admin API | `/03_agent` | `CONTEXT.md` |
| Admin panel, chat interface, notifications | `/04_admin` | `CONTEXT.md` |

---

# Database Schema (PostgreSQL)

## Tables

**`customers`** — PII encrypted at field level. SCD Type 2 versioning. No plaintext personal data stored.
- `id` UUID PK (unique per version row)
- `telegram_id_hash` VARCHAR — hashed for lookup, never raw; stable across versions
- `nombre_enc` BYTEA — AES-256 encrypted
- `email_enc` BYTEA — AES-256 encrypted
- `telefono_enc` BYTEA — AES-256 encrypted
- `direccion_enc` BYTEA — AES-256 encrypted
- `consent` BOOLEAN — explicit consent flag (Ley 8968)
- `consent_at` TIMESTAMP
- `deleted_at` TIMESTAMP — right to erasure; set on ALL version rows simultaneously
- `created_at` TIMESTAMP — preserved from the original row across all versions
- `valid_from` TIMESTAMP — when this version became active
- `valid_to` TIMESTAMP — when superseded (NULL = still current)
- `is_current` BOOLEAN — true for exactly one row per customer (enforced by partial unique index)
- `version` INTEGER — monotonically increasing (starts at 1)

**`conversations`** — pointer to Redis only, no message content in PostgreSQL.
- `id` UUID PK
- `customer_id` UUID FK
- `redis_key` VARCHAR — key to retrieve history from Redis
- `status` VARCHAR
- `started_at`, `updated_at` TIMESTAMP

**`materials`** — source of truth for stock. Protected by SELECT FOR UPDATE.
- `id` UUID PK
- `nombre` VARCHAR
- `color` VARCHAR
- `acabado` VARCHAR
- `stock_unidades` INTEGER — critical field, ACID-protected
- `precio_por_gramo` DECIMAL
- `descripcion` VARCHAR
- `activo` BOOLEAN
- `updated_at` TIMESTAMP

**`orders`** — full print specs. Linked to customer, conversation, material.
- `id` UUID PK
- `customer_id` UUID FK
- `conversation_id` UUID FK
- `material_id` UUID FK
- `reference` VARCHAR — human-readable (e.g. IMP-2026-0042)
- `alto_cm`, `ancho_cm`, `largo_cm` DECIMAL
- `cantidad` INTEGER
- `infill_pct` INTEGER
- `acabado` VARCHAR
- `peso_gramos` DECIMAL
- `precio_total` DECIMAL
- `status` VARCHAR — pending → confirmed → printing → ready → delivered
- `estimated_at` TIMESTAMP — delivery estimate
- `delivered_at` TIMESTAMP
- `created_at` TIMESTAMP

**`order_status_log`** — full audit trail of every status change.
- `id` UUID PK
- `order_id` UUID FK
- `status_anterior` VARCHAR
- `status_nuevo` VARCHAR
- `cambiado_por` VARCHAR — 'agent' | 'admin'
- `nota` TEXT
- `created_at` TIMESTAMP

**`stock_alerts`** — triggered when material stock hits zero or threshold.
- `id` UUID PK
- `material_id` UUID FK
- `stock_al_momento` INTEGER
- `tipo` VARCHAR — 'agotado' | 'bajo'
- `notificado` BOOLEAN
- `created_at` TIMESTAMP

---

# Agent Scope

The LLM agent handles:
- Material consultation (availability, properties, recommendations by use case)
- Design-to-spec guidance (guides client through material, infill, finish, dimensions)
- Quotation generation
- Order creation (with ACID stock validation)
- Order status tracking
- Delivery timeline estimates

The agent does NOT handle:
- Payments (cash on delivery, between owner and client directly)
- File conversion (STL, CAD) — escalates to owner
- Unusual or complex designs — escalates to owner

---

# Order Status Flow

```
pending → confirmed → printing → ready → delivered
                                              ↑
                                    Owner marks in admin panel
confirmed → cancelled    (client cancels before printing)
confirmed → on_hold      (material runs out mid-process)
```

---

# Python Environment Setup

**Every session that involves Python code must follow this order. No exceptions.**

```bash
# 1. Create virtual environment (first time only)
python -m venv .venv

# 2. Activate it (every session)
source .venv/bin/activate          # macOS / Linux
.venv\Scripts\activate             # Windows

# 3. Install all dependencies
pip install -r requirements.txt

# 4. After installing any new package, pin its version immediately
pip freeze > requirements.txt
```

### Rules
- Never install packages globally. All installs go inside `.venv`.
- Never commit `.venv/` to git — it is in `.gitignore`.
- After every `pip install <package>`, run `pip freeze > requirements.txt` before committing.
- `requirements.txt` must always reflect the exact versions running in `.venv` — no unpinned ranges (e.g. `fastapi==0.111.0`, not `fastapi>=0.111`).
- If a new dependency is added mid-task, update `requirements.txt` as part of the same commit as the code that uses it.

---

# Naming Conventions

- Date data types: `yyyy-MMM-dd` format.
- Table names: `snake_case`, plural.
- File names: `snake_case`.
- Python functions: `snake_case`.
- Environment variables: `UPPER_SNAKE_CASE`.
- UUIDs as primary keys everywhere.
- Encrypted fields suffix: `_enc`. Hashed fields suffix: `_hash`.

---

# CLAUDE_NOTES.md — Initial Setup

On first run, create `CLAUDE_NOTES.md` with:

```markdown
# Claude Notes

## Task Log

| Task | Timestamp beginning | Timestamp ending | Claude notes |
|------|---------------------|------------------|--------------|
| Initial setup | | | Challenge: <br> Solution: <br> Improvements: |

## System Improvement Points

> Observations from reviewing all project files (CLAUDE.md, CLAUDE_LAW.md, CONTEXT.md files).
> Add entries as the project progresses.
```
