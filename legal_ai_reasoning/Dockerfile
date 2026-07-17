FROM python:3.11-slim

ENV PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip setuptools wheel

COPY requirements.txt pyproject.toml ./
COPY legal_ai_reasoning ./legal_ai_reasoning
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps .

EXPOSE 8003

CMD ["uvicorn", "legal_ai_reasoning.main:app", "--host", "0.0.0.0", "--port", "8003"]
