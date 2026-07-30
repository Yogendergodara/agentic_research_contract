# Legal AI — Monorepo

Multi-agent legal AI system: one public gateway orchestrating research and contract-review agents over shared document/retrieval MCP services.

## Repository layout

| Folder | What it is | Consumed by |
|--------|------------|-------------|
| `legal_ai_platform/` | **Public API gateway + orchestration** (FastAPI, `:8080`). Classifies queries, routes to agents, owns session memory. | Clients (UI / Java backend / curl) |
| `review_agent/` | **Contract review agent** (LangGraph library — no server). Entry: `review_agent.graph.review_graph.run_review()`. | `legal_ai_platform` (`task_type: review`) |
| `research_agent/` | **Research agent** (LangGraph library — package `research_agent`). | `legal_ai_platform` (`task_type: research`) |
| `document_core/` | Document ingest / parent-child indexing / grounding **library**. | `document-mcp`, `review_agent` |
| `infra/` | MCP servers + infra: `mcp/retrieval_server` (`:8001`), `mcp/document_server` (`:8003`), docker-compose (Postgres+pgvector `:5435`), startup scripts. | Platform + agents |
| `legal_ai_reasoning/` | **Reasoning MCP** (FastAPI, package `legal_ai_reasoning`, host `:8004` / container `:8003`) — summarize, structured output, citation verify, hallucination detect. | Platform `SummaryAgent` + future agents |
| `client/` | React frontend + Java (Spring) backend proxying to the platform gateway. | End users |
| `e2e_harness/` | E2E benchmark harness, fixtures, and dev UI (`:8090`) for contract review testing. | Developers / QA |
| `review_agent/docs/review_plans/` | Contract review implementation and phase planning documents. | Developers |

## Request flow

```
Client → POST /query (legal_ai_platform :8080)
           ↓
   QueryOrchestrator → TaskClassifier (explicit task_type | context | intent regex)
           ↓
   AgentRegistry ── "research" → ResearchAgent → retrieval-mcp (:8001)
                └── "review"   → ReviewAgent   → run_review() → document-mcp (:8003)
                                                                    ↓
                                                     Postgres + pgvector (:5435)
```

Aliases `contract` and `compliance` also route to the review agent. Review requests
require `contract_text` or `contract_document_id` (see `legal_ai_platform/README.md`).

## Quick start (Podman / Windows)

```powershell
# Rebuild all production containers and launch stack:
.\build.ps1 -Start
```

## Service Ports

| Service | Port | Endpoint |
|---------|------|----------|
| Frontend UI | `3000` | `http://localhost:3000` |
| Platform Gateway | `8000` | `http://localhost:8000/health` |
| Java Backend | `8081` | `http://localhost:8081/api/v1/health` |
| retrieval-mcp | `8002` | `http://localhost:8002/health` |
| document-mcp | `8003` | `http://localhost:8003/health` |
| reasoning-mcp | `8004` | `http://localhost:8004/health` |
| SearXNG Metasearch | `3003` | `http://localhost:3003/` |
| Postgres (pgvector) | `5435` | `localhost:5435` |
| Redis Cache | `6379` | `localhost:6379` |

## Tests / CI

`.github/workflows/review-ci.yml` runs: review_agent unit tests, routing golden gate,
platform tests (incl. the review gateway e2e), and Postgres integration tests.

Locally:

```powershell
cd review_agent; python -m pytest -m "not integration" -q
cd document_core;       python -m pytest -q
cd legal_ai_platform;   python -m pytest -q
```
