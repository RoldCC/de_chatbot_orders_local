"""
privacy.py — Single source of truth for all encryption and PII handling.

This is the ONLY file in the project allowed to call encrypt() or decrypt().
All other files work with UUIDs and anonymized references only.

Encryption: AES-256-GCM (AEAD — Authenticated Encryption with Associated Data).
  - AES-256: 256-bit key = stronger than AES-128 used internally by Fernet.
  - GCM mode: provides both confidentiality AND integrity in a single operation.
    Attempting to tamper with ciphertext causes decryption to fail, not silently
    return corrupted data. This eliminates the need for a separate HMAC.

PII detection: Microsoft Presidio with the Spanish spaCy model.
  - Scans outgoing Redis messages for names, phones, emails, addresses.
  - Replaces detected entities with [REDACTADO] before storage.
"""

import os
import hashlib
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from presidio_analyzer import AnalyzerEngine
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

# ── Encryption setup ──────────────────────────────────────────────────────────
# Key is loaded once at module import. ENCRYPTION_KEY must be a 64-char hex
# string (32 bytes = 256 bits). Generate with:
#   python -c "import os; print(os.urandom(32).hex())"
_key = bytes.fromhex(os.environ["ENCRYPTION_KEY"])
_aesgcm = AESGCM(_key)

# ── Presidio setup ────────────────────────────────────────────────────────────
# Both engines are instantiated once at module level (expensive to create) and
# reused across all calls. AnalyzerEngine detects PII; AnonymizerEngine replaces it.
_analyzer = AnalyzerEngine()
_anonymizer = AnonymizerEngine()

# Operator that replaces any detected PII entity with the literal string [REDACTADO].
_REDACT_OP = {"DEFAULT": OperatorConfig("replace", {"new_value": "[REDACTADO]"})}


def encrypt(data: str) -> bytes:
    """Encrypt a plaintext string and return nonce + ciphertext as bytes.

    A new 96-bit (12-byte) nonce is generated for every encryption call.
    Reusing a nonce with the same key is a critical AES-GCM vulnerability —
    os.urandom guarantees uniqueness in practice.

    The nonce is prepended to the ciphertext so decrypt() can extract it
    without needing a separate storage field.

    Stored format: [ 12 bytes nonce ][ N bytes ciphertext+tag ]
    """
    nonce = os.urandom(12)
    ct = _aesgcm.encrypt(nonce, data.encode(), None)
    return nonce + ct


def decrypt(data: bytes) -> str:
    """Decrypt bytes previously produced by encrypt().

    Splits the stored blob into nonce (first 12 bytes) and ciphertext (remainder),
    then decrypts and decodes to UTF-8 string.

    Raises InvalidTag if the ciphertext has been tampered with.
    """
    nonce, ct = data[:12], data[12:]
    return _aesgcm.decrypt(nonce, ct, None).decode()


def hash_telegram_id(telegram_id: int | str) -> str:
    """Return a SHA-256 hex digest of the Telegram user ID.

    Used for customer lookup without storing the raw numeric ID.
    SHA-256 is a one-way function: the hash cannot be reversed to recover
    the original Telegram ID, which satisfies the minimum-data principle.
    """
    return hashlib.sha256(str(telegram_id).encode()).hexdigest()


async def update_customer(pool, customer_id: str, **fields) -> dict:
    """Create a new SCD2 version row when a customer updates their PII.

    Supported keyword arguments: nombre, email, telefono, direccion.
    Fields not supplied are copied (still encrypted) from the current row.

    Returns {"id": <new_uuid>, "version": <new_version_number>}.
    Raises ValueError if customer_id does not point to an is_current row.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "SELECT * FROM customers WHERE id = $1 AND is_current = TRUE FOR UPDATE",
                customer_id,
            )
            if row is None:
                raise ValueError(f"Customer {customer_id} not found or not current")

            # Close the current version.
            await conn.execute(
                "UPDATE customers SET valid_to = NOW(), is_current = FALSE WHERE id = $1",
                customer_id,
            )

            def _enc_field(kwarg: str, col: str):
                # If a new plaintext value was supplied, encrypt it.
                # Otherwise, copy the existing ciphertext bytes unchanged.
                if kwarg in fields and fields[kwarg] is not None:
                    return encrypt(fields[kwarg])
                raw = row[col]
                return bytes(raw) if raw else None

            new_version = row["version"] + 1
            new_id = await conn.fetchval(
                """INSERT INTO customers
                       (telegram_id_hash, nombre_enc, email_enc, telefono_enc, direccion_enc,
                        consent, consent_at, deleted_at, created_at,
                        valid_from, valid_to, is_current, version)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, NOW(), NULL, TRUE, $10)
                   RETURNING id""",
                row["telegram_id_hash"],
                _enc_field("nombre",    "nombre_enc"),
                _enc_field("email",     "email_enc"),
                _enc_field("telefono",  "telefono_enc"),
                _enc_field("direccion", "direccion_enc"),
                row["consent"],
                row["consent_at"],
                row["deleted_at"],
                row["created_at"],   # preserve original created_at across versions
                new_version,
            )
            return {"id": str(new_id), "version": new_version}


def redact_pii(text: str) -> str:
    """Scan text for PII and replace detected entities with [REDACTADO].

    Called on every incoming message before it is written to Redis.
    Clients may voluntarily include their name, phone, or address in messages;
    this ensures that information never enters the unencrypted Redis store.

    Returns the original text unchanged if no PII is detected (fast path).
    """
    results = _analyzer.analyze(text=text, language="es")
    if not results:
        return text
    return _anonymizer.anonymize(text=text, analyzer_results=results,
                                 operators=_REDACT_OP).text
