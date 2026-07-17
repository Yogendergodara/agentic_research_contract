"""FastAPI entrypoint for the Reasoning MCP service."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from legal_ai_reasoning import config
from legal_ai_reasoning.models.schemas import HealthResponse
from legal_ai_reasoning.tools import detect_hallucination, llm_call, structured_output, summarize, verify_citation
from legal_ai_reasoning.utils.logging_config import configure_logging, get_logger
from legal_ai_reasoning.utils.request_context import clear_request_context, resolve_request_id

logger = get_logger(__name__)

CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:3000",
    "http://172.27.151.4:3000",
]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging(config.LOG_LEVEL)
    logger.info(
        "reasoning_mcp_startup",
        extra={"provider": config.LLM_PROVIDER, "port": config.PORT},
    )
    yield
    logger.info("reasoning_mcp_shutdown")


app = FastAPI(
    title="Reasoning MCP",
    description="Centralized LLM reasoning layer for Legal AI platform agents",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(llm_call.router)
app.include_router(summarize.router)
app.include_router(structured_output.router)
app.include_router(verify_citation.router)
app.include_router(detect_hallucination.router)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    request_id = resolve_request_id(request.headers.get("X-Request-ID"))
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    finally:
        clear_request_context()
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or "unknown"
    logger.error(
        "internal_error",
        extra={
            "request_id": request_id,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
        },
    )
    return JSONResponse(
        status_code=500,
        content={"error": "internal_error", "request_id": request_id},
    )


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness + optional provider probe (bounded so Docker healthchecks stay fast)."""
    import asyncio

    provider_ok = False
    try:
        client = config.get_llm_client()
        provider_ok = await asyncio.wait_for(client.health_check(), timeout=8.0)
    except Exception:
        logger.exception("health_check_failed")

    return HealthResponse(
        status="ok" if provider_ok else "degraded",
        provider=config.LLM_PROVIDER,
    )
