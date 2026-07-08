# Legal AI Platform

**Single API gateway** for all agents (research, contract review, and future specialists).

## Architecture

```
Client (UI / curl / CLM)
        ↓
POST /query  — legal_ai_platform (:8080)   ← ONLY public entry
        ↓
Query Orchestrator + Task Classifier
        ↓
   +---------+---------+
   |                   |
ResearchAgent     ReviewAgent
   |                   |
retrieval-mcp     document-mcp
   |                   |
document_core (library, used by document-mcp)
```

There is **no separate** public `/review` service. Both agents use the same gateway.

## Quick start

1. Start MCP servers (from `Legal ai/`):

   ```bash
   docker compose up -d retrieval-mcp document-mcp
   ```

   Or locally:

   ```bash
   uvicorn mcp.retrieval_server.main:app --port 8001
   uvicorn mcp.document_server.main:app --port 8003
   ```

2. Install and run the platform:

   ```bash
   cd legal_ai_platform
   pip install -e ".[dev]"
   cp .env.example .env
   legal-ai-gateway
   ```

   **HTTP/2 for remote Java clients** — enable TLS + HTTP/2 in `.env`:

   ```bash
   PLATFORM_HTTP2=true
   PLATFORM_SSL_CERTFILE=certs/dev-cert.pem
   PLATFORM_SSL_KEYFILE=certs/dev-key.pem
   ```

   Generate a self-signed certificate (include your server's LAN IP so other PCs can connect):

   ```bash
   python -m legal_ai_platform.scripts.generate_dev_cert --san IP:192.168.1.42
   legal-ai-gateway
   ```

   Clients must use `https://YOUR_SERVER_IP:8080`. Java example:

   ```java
   HttpClient client = HttpClient.newBuilder()
       .version(HttpClient.Version.HTTP_2)
       .sslContext(trustSelfSignedCert())  // dev only
       .build();
   ```

   For production, use a CA-signed certificate (e.g. Let's Encrypt) instead of the dev script.

   HTTP/1.1 fallback (no TLS): set `PLATFORM_HTTP2=false` or run
   `uvicorn legal_ai_platform.gateway.app:app --host 0.0.0.0 --port 8080`.

3. List registered agents:

   ```bash
   curl http://localhost:8080/agents
   ```

4. Submit a query (``session_id`` is created by your frontend and must be sent on every request):

   ```bash
   curl -X POST http://localhost:8080/query \
     -H "Content-Type: application/json" \
     -d '{"query": "What is the limitation period for breach of contract in India?", "session_id": "your-frontend-session-id"}'
   ```

## Multi-turn (clarification) sessions

The Research Agent may ask a clarifying question before researching. When the
response has `"awaiting_input": true`, send the next message with the **same**
`session_id` your frontend already owns:

```bash
# First call
curl -X POST http://localhost:8080/query \
  -H "Content-Type: application/json" \
  -d '{"query": "I need help with a contract dispute", "session_id": "your-frontend-session-id"}'

# Follow-up — reuse the same session_id (the platform never generates one)
curl -X POST http://localhost:8080/query \
  -H "Content-Type: application/json" \
  -d '{"query": "It is a SaaS vendor agreement governed by Indian law", "session_id": "your-frontend-session-id"}'
```

## Contract review (text MVP)

```bash
curl -X POST http://localhost:8080/query \
  -H "Content-Type: application/json" \
  -d '{
    "task_type": "review",
    "tenant_id": "demo",
    "contract_title": "Vendor MSA",
    "contract_text": "12.2 Limitation of Liability. Liability shall not exceed fees paid in the prior twelve months.",
    "policies": [
      {
        "title": "Vendor Policy",
        "text": "4. Limitation of Liability. Liability cap is twelve months of fees."
      }
    ],
    "contract_type": "msa"
  }'
```

Response `artifacts.report` contains structured JSON; `output` is markdown.

Classifier also routes to review when `contract_text` + `policies` are present, or when the query matches review intent patterns.

## Environment

| Variable | Default | Purpose |
|----------|---------|---------|
| `RETRIEVAL_SERVER_URL` | `http://localhost:8001` | Research MCP |
| `DOCUMENT_SERVER_URL` | `http://localhost:8003` | Document MCP |
| `AGENT_TIMEOUT_SECONDS` | `300` | Max agent runtime |
| `DATABASE_URL` | postgres on `:5435` | Postgres session/memory backends |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | — | Shared LLM credentials (research + review agents read process env) |
| `REVIEW_LLM_API_KEY` | — | Optional review-only LLM key override |

Review pipeline flags (`REVIEW_PIPELINE_MODE`, `REVIEW_POLICY_SCOPE`, …) load from
`review/review_agent/.env`; process env vars set here override that file. See
`review/review_agent/.env.example` for the full list.

On Windows, `Legal ai/scripts/start_legal_ai_platform.ps1` installs all four editable
packages (document_core, review_agent, research agent, platform) and starts the gateway.

## Adding a new agent

1. Implement `agents/<name>/<name>_agent.py` extending `BaseAgent`.
2. Register in `container.py`: `registry.register("task_type", agent)`.
3. Add classifier rules in `orchestration/classifier.py` if needed.

No orchestrator changes required.
