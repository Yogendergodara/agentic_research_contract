# syntax=docker/dockerfile:1
FROM python:3.11-slim

ENV PIP_DEFAULT_TIMEOUT=600 \
    PIP_RETRIES=10

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip setuptools wheel

# ── Dependencies FIRST (cached across code edits) ──────────────────────────
COPY ["infra/scripts/docker_install_cpu_torch.sh", "/tmp/docker_install_cpu_torch.sh"]
RUN --mount=type=cache,target=/root/.cache/pip \
    chmod +x /tmp/docker_install_cpu_torch.sh \
    && sh /tmp/docker_install_cpu_torch.sh \
    && rm -f /tmp/docker_install_cpu_torch.sh

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --retries 10 --timeout 600 \
    "numpy>=1.24.0" "scipy>=1.10.0" "scikit-learn>=1.3.0"

COPY ["infra/requirements.txt", "requirements.txt"]
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

# ── Application source LAST (rebuilds in seconds on code edits) ─────────────
COPY research_agent /research_agent
COPY legal_ai_platform /legal_ai_platform
COPY document_core ./document_core
COPY review_agent/review_agent ./review_agent

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install /research_agent /legal_ai_platform -e ./document_core -e ./review_agent

COPY ["infra/mcp/", "mcp/"]
COPY ["infra/db/", "db/"]
COPY ["infra/scripts/", "scripts/"]
COPY ["infra/crawler/", "crawler/"]

EXPOSE 8001

CMD ["uvicorn", "mcp.retrieval_server.main:app", "--host", "0.0.0.0", "--port", "8001"]
