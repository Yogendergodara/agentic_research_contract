# Reasoning MCP

Centralized LLM reasoning layer for the Legal AI platform. Research Agent, Contract Review Agent, and future agents call this service instead of invoking an LLM provider directly.

## Capabilities

- **LLM calling** with tiered model routing (`fast` / `medium` / `complex`)
- **Summarization** for chat history, uploaded documents, and raw text
- **Structured output** with JSON schema validation and one retry on validation failure
- **Citation verification** (Statute Verification Gate)
- **Hallucination detection** against provided source context

## Provider abstraction

All tools depend on `BaseLLMClient` via `config.get_llm_client()`. Switch providers with environment variables only — no tool code changes required.

```bash
# Current provider (Groq — get key at https://console.groq.com/keys)
LLM_PROVIDER=groq
GROQ_API_KEY=your-key

# Legacy Mistral
# LLM_PROVIDER=mistral
# MISTRAL_API_KEY=your-key

# Future self-hosted vLLM (OpenAI-compatible)
# LLM_PROVIDER=vllm_selfhosted
# VLLM_BASE_URL=http://localhost:8005/v1
```

`legal_ai_reasoning/clients/vllm_client.py` is fully implemented and ready once a GPU-hosted model is available.

## Quick start

```bash
cd legal_ai_reasoning
cp .env.example .env
pip install -e ".[dev]"
# or: pip install -r requirements.txt
uvicorn legal_ai_reasoning.main:app --host 0.0.0.0 --port 8004
```

Health check:

```bash
curl http://localhost:8004/health
```

## Endpoints

### POST /tools/llm_call

```bash
curl -X POST http://localhost:8004/tools/llm_call \
  -H "Content-Type: application/json" \
  -H "X-Request-ID: demo-001" \
  -d '{
    "prompt": "Explain Section 27 of the Indian Contract Act in one paragraph.",
    "model_tier": "medium",
    "max_tokens": 500,
    "temperature": 0.3,
    "json_mode": false
  }'
```

### POST /tools/summarize

```bash
curl -X POST http://localhost:8004/tools/summarize \
  -H "Content-Type: application/json" \
  -d '{
    "source_type": "raw_text",
    "content": "Long contract text...",
    "length": "brief",
    "focus": "risk clauses only"
  }'
```

### POST /tools/structured_output

```bash
curl -X POST http://localhost:8004/tools/structured_output \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Extract party names from the contract.",
    "model_tier": "fast",
    "json_schema": {
      "type": "object",
      "properties": {
        "parties": {"type": "array", "items": {"type": "string"}}
      },
      "required": ["parties"]
    }
  }'
```

### POST /tools/verify_citation

```bash
curl -X POST http://localhost:8004/tools/verify_citation \
  -H "Content-Type: application/json" \
  -d '{
    "source_text": "Section 111 of the Customs Act, 1962 ...",
    "citation_claim": "Section 415 IPC defines cheating."
  }'
```

Expected for mismatched source/claim: `"verified": false`.

### POST /tools/detect_hallucination

```bash
curl -X POST http://localhost:8004/tools/detect_hallucination \
  -H "Content-Type: application/json" \
  -d '{
    "generated_text": "The court held that Section 415 IPC applies.",
    "source_context": "Section 111 of the Customs Act, 1962 ..."
  }'
```

## Docker (standalone)

```bash
docker build -t legal-ai-reasoning .
docker run --env-file .env -p 8004:8003 legal-ai-reasoning
```

Host port **8004** avoids clashing with document-mcp on host `8003`.

## Docker Compose (full platform)

From `infra/`:

1. Put `GROQ_API_KEY=...` in `infra/.env` (get key at https://console.groq.com/keys).
2. Build and start:

```bash
cd infra
sudo docker compose up -d --build reasoning-mcp legal-ai-platform
```

- Internal URL (other containers): `http://reasoning-mcp:8003`
- Host URL: `http://localhost:8004`
- Platform uses `REASONING_SERVER_URL=http://reasoning-mcp:8003` automatically.

Summarization via platform gateway:

```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{
    "query": "Summarize this",
    "task_type": "summary",
    "context": {
      "content": "Paste chat transcript or document text here",
      "length": "brief"
    }
  }'
```

Chat history summarization (pass prior turns):

```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{
    "query": "Summarize our conversation",
    "task_type": "summary",
    "conversation_history": [
      {"role": "user", "content": "What is Section 27?"},
      {"role": "assistant", "content": "It voids restraint of trade agreements."}
    ]
  }'
```

## Tests

```bash
pytest
```

Tests use a mock LLM client and do not call external providers.

## Logging

Structured JSON logs include `request_id`, `tool_name`, latency, and token usage. Full document bodies and API keys are never logged — only length and truncated previews.

## Model tiers

Tier mapping lives in `model_router.py`:

| Tier | Groq (default) | Mistral (legacy) |
|------|----------------|------------------|
| fast | llama-3.1-8b-instant | mistral-small-latest |
| medium | llama-3.3-70b-versatile | mistral-medium-latest |
| complex | llama-3.3-70b-versatile | mistral-large-latest |

When switching to `vllm_selfhosted`, update only the mapping in `model_router.py` for your deployed model names.
