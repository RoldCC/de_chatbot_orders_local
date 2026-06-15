# ── Base image ────────────────────────────────────────────────────────────────
# python:3.11-slim keeps the image small while still providing the full CPython
# runtime. The -slim variant removes test suites, documentation and other
# non-essential files compared to the full image.
FROM python:3.11-slim

# ── Non-root user ─────────────────────────────────────────────────────────────
# Running as root inside a container is a security risk: if the process is
# compromised, the attacker gets root on the host namespace.
# We create a dedicated user 'app' and switch to it before the final CMD.
RUN useradd --create-home --no-log-init app

# All subsequent commands run from /app, which will also be the working
# directory when the container starts.
WORKDIR /app

# ── Dependency installation ───────────────────────────────────────────────────
# Copy requirements first so Docker can cache this layer. If only application
# code changes (not requirements.txt), the pip install layer is not re-run,
# which saves several minutes on every rebuild.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    # Download the Spanish spaCy language model required by Presidio to detect
    # PII (names, phone numbers, emails, addresses) in Spanish-language messages.
    # This runs at build time so the container starts immediately without needing
    # to download the model at runtime.
    && python -m spacy download es_core_news_sm

# ── Application code ──────────────────────────────────────────────────────────
# Copy the entire project root into /app. This makes all modules available
# regardless of which service (fastapi or streamlit) runs from this image.
COPY . .

# Switch to the non-root user before the process starts.
USER app

# ── Default command ───────────────────────────────────────────────────────────
# --app-dir 03_agent tells uvicorn to add 03_agent/ to sys.path and look for
# main:app there. We cannot use the module path "03_agent.main" because Python
# identifiers cannot start with a digit. The streamlit service overrides this
# CMD in docker-compose.yml.
CMD ["uvicorn", "main:app", "--app-dir", "03_agent", "--host", "0.0.0.0", "--port", "8000"]
