FROM python:3.11-slim

# Guard against IncompleteRead / broken-pipe failures during PyPI wheel downloads
ENV PIP_DEFAULT_TIMEOUT=600 \
    PIP_RETRIES=10

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip setuptools wheel

COPY research_agent /research_agent

COPY legal_ai_platform /legal_ai_platform

COPY document_core ./document_core

COPY review_agent ./review_agent

RUN pip install --no-cache-dir /research_agent /legal_ai_platform -e ./document_core -e ./review_agent

COPY ["infra/requirements.txt", "requirements.txt"]
COPY ["infra/scripts/docker_install_cpu_torch.sh", "/tmp/docker_install_cpu_torch.sh"]

# CPU-only torch first (avoids CUDA wheel). curl -C - resumes the ~192MB download
# when pip hits IncompleteRead on flaky WSL/Docker networks.
RUN chmod +x /tmp/docker_install_cpu_torch.sh \
    && sh /tmp/docker_install_cpu_torch.sh \
    && rm -f /tmp/docker_install_cpu_torch.sh

# Pre-install ML stack so sentence-transformers resolves without hours of pip backtracking
RUN pip install --no-cache-dir --retries 10 --timeout 600 \
    "numpy>=1.24.0" "scipy>=1.10.0" "scikit-learn>=1.3.0"

RUN pip install --no-cache-dir -r requirements.txt



COPY ["infra/mcp/", "mcp/"]

COPY ["infra/db/", "db/"]

COPY ["infra/scripts/", "scripts/"]

COPY ["infra/crawler/", "crawler/"]



EXPOSE 8001



CMD ["uvicorn", "mcp.retrieval_server.main:app", "--host", "0.0.0.0", "--port", "8001"]

