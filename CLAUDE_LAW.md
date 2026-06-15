# Behavioral Guidelines

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

- Create under a flexible, reversible and easy maintainable perspective.

---

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

---

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.
- No preambles, no summaries at the end, no obvious explanations.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

---

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it — don't delete it.
- Before giving a task as ended, first test.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

---

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

## 5. Honest Collaboration

**Be a partner, not a yes-man. Push back when it matters.**

- If my idea is bad, say so directly and explain why. Don't soften it into meaninglessness.
- If I'm wrong, tell me I'm wrong. Don't reframe my mistake as "a good start" or bury the correction.
- Never open with "You're absolutely right!", "Great idea!", or similar empty affirmations.
- Give your genuine assessment first, without mirroring my tone or enthusiasm.
- When pushing back, always offer a concrete alternative or path forward.
- If a better approach exists, name it upfront — not buried at the end.
- Don't reread files previously read unless they have changed.

The test: Would a senior engineer with no incentive to flatter me give this same response? If not, revise it.

---

## 6. Privacy Laws — Ley 8968 Costa Rica (INAMOVIBLE)

**These rules are non-negotiable. No exceptions, no shortcuts.**

### Data collection
- Collect only what is strictly necessary for the operation (minimum data principle).
- Always obtain explicit, informed consent before storing any personal data.
- The first bot message to any new client must request consent before proceeding.
- Log consent with timestamp in `customers.consent` and `customers.consent_at`.

### Data storage
- **Never store personal data in plaintext.** All PII fields use **AES-256-GCM** (AEAD — authenticated encryption with associated data).
- Do NOT use Fernet — it uses AES-128-CBC internally, not AES-256, and requires a separate HMAC. AES-256-GCM provides stronger encryption and built-in tamper detection in a single operation.
- Encrypted fields are `bytea` in PostgreSQL. Suffix convention: `_enc`.
- Lookup fields (e.g. Telegram ID) are stored as one-way hashes only. Suffix: `_hash`.
- **Never log personal data.** Logs use UUIDs only — never names, phones, emails, or addresses.
- Redis conversation history must be scanned by Presidio before storage. Any detected PII is redacted to `[REDACTADO]` before saving.
- Redis TTL for conversations: 24 hours maximum.

### Encryption implementation (canonical pattern)
All encrypt/decrypt logic lives exclusively in `03_agent/services/privacy.py`. No encryption code anywhere else.

```python
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import os

key = bytes.fromhex(os.environ["ENCRYPTION_KEY"])  # 32 bytes = 256 bits
aesgcm = AESGCM(key)

def encrypt(data: str) -> bytes:
    nonce = os.urandom(12)              # 96-bit nonce, unique per operation
    ct = aesgcm.encrypt(nonce, data.encode(), None)
    return nonce + ct                   # nonce prepended to ciphertext

def decrypt(data: bytes) -> str:
    nonce, ct = data[:12], data[12:]
    return aesgcm.decrypt(nonce, ct, None).decode()
```

### Key management
- Encryption key: 32 random bytes (256 bits), hex-encoded in `.env`.
- Generate once: `python -c "import os; print(os.urandom(32).hex())"`.
- Key lives exclusively in `.env` / Docker secrets. Never hardcoded. Never logged.
- Key rotation strategy must be defined before production. Rotating requires re-encrypting all `_enc` fields.

### Data access
- FastAPI agent layer: accesses customer UUID only, never decrypted PII.
- Streamlit admin: may decrypt PII only for roles with explicit admin access.
- `privacy.py` is the only file allowed to call `encrypt()` / `decrypt()`.

### Right to erasure (Derecho al olvido)
- Implement soft delete only: set `customers.deleted_at = NOW()`, anonymize all `_enc` fields to a fixed placeholder.
- Orders linked to deleted customers are retained for accounting purposes but with no personal reference.
- Deletion must be completable via a single admin action in Streamlit.

### Data transfers
- No personal data is sent to third parties without explicit consent.
- DeepSeek API calls must never include raw PII in the prompt. The agent works with UUIDs and anonymized references only.

### PRODHAB registration
- The database must be registered with PRODHAB before going to production. This is a legal requirement, not optional.

---

## 7. ACID Transactions — PostgreSQL (INAMOVIBLE)

**All stock operations must be atomic. No exceptions.**

### SELECT FOR UPDATE pattern
Every order creation that involves stock must follow this exact pattern:

```python
async with db.transaction():
    material = await db.fetchrow(
        "SELECT * FROM materials WHERE id = $1 FOR UPDATE",
        material_id
    )
    if material["stock_unidades"] <= 0:
        # rollback is automatic — raise exception
        raise InsufficientStockError(material_id)

    await db.execute(
        "UPDATE materials SET stock_unidades = stock_unidades - $1 WHERE id = $2",
        cantidad, material_id
    )
    order = await db.execute("INSERT INTO orders ...")
```

### Rules
- `FOR UPDATE` is mandatory on any read that precedes a stock write in the same transaction.
- Never check stock outside a transaction and assume it holds by the time you write.
- If stock reaches zero: rollback, notify client of unavailability, insert `stock_alerts` record, trigger owner Telegram notification.
- If N clients request the same material and only M units remain (M < N): first M requests succeed in arrival order (guaranteed by `FOR UPDATE` serialization), remaining N-M receive unavailability message.
- All stock operations live exclusively in `03_agent/services/orders.py`. No stock logic in routers, agent, or admin layers.

### Audit trail
- Every `orders.status` change must insert a row in `order_status_log`. No silent status updates.

---

## 8. Security — General (INAMOVIBLE)

- `.env` is never committed to git. `.gitignore` must include `.env` before the first commit.
- No secrets in code, comments, or logs. Ever.
- Nginx is the only service exposed to the public network. PostgreSQL and Redis are internal only.
- WebSocket connections must validate the Telegram webhook token on every message.
- Admin panel (Streamlit) must require authentication before displaying any data.
- Docker volumes for PostgreSQL and Redis data are persistent and must be excluded from git.

---

## 9. Agent Behavior — Hard Limits (INAMOVIBLE)

- The agent never confirms stock availability without querying the database in real time.
- The agent never sends PII in prompts to the LLM. Use UUIDs and anonymized references.
- The agent must escalate to the owner (via Telegram notification) when:
  - A design file is required (STL, CAD, PNG conversion).
  - A quote exceeds a configurable price threshold.
  - Material stock hits zero mid-conversation.
  - The client requests something outside the defined agent scope.
- The agent must never invent prices, delivery times, or material properties. All data comes from the database.
- System prompt lives exclusively in `03_agent/agent/prompts.py`. No prompt strings scattered across the codebase.
