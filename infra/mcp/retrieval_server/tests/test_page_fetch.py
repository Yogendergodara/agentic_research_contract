"""Tests for page_fetch integration."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp.retrieval_server.config import Settings
from mcp.retrieval_server.integrations.page_fetch import fetch_clean_text


@pytest.mark.asyncio
async def test_fetch_clean_text_returns_expected_shape() -> None:
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = "<html><body><p>Legal article content here.</p></body></html>"
    mock_response.url = "https://example.com/article"
    mock_response.headers = {"content-type": "text/html; charset=utf-8"}

    settings = Settings()

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_response
        with patch("trafilatura.extract", return_value="Legal article content here."):
            with patch("trafilatura.extract_metadata") as mock_meta:
                meta = MagicMock()
                meta.title = "Test Article"
                meta.date = "2024-01-01"
                mock_meta.return_value = meta

                result = await fetch_clean_text(
                    "https://example.com/article",
                    request_id="req-pf-1",
                    settings=settings,
                )

    assert result["url"] == "https://example.com/article"
    assert result["title"] == "Test Article"
    assert "Legal article" in result["text"]
    assert result["raw_html_len"] > 0
    assert "published" in result


@pytest.mark.asyncio
async def test_fetch_does_not_log_full_body(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    caplog.set_level(logging.INFO)
    long_text = "x" * 5000

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = f"<html><body>{long_text}</body></html>"
    mock_response.url = "https://example.com/long"
    mock_response.headers = {"content-type": "text/html; charset=utf-8"}

    settings = Settings()

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_response
        with patch("trafilatura.extract", return_value=long_text):
            with patch("trafilatura.extract_metadata", return_value=None):
                await fetch_clean_text("https://example.com/long", request_id="req-pf-2", settings=settings)

    assert long_text not in caplog.text


@pytest.mark.asyncio
async def test_fetch_pdf_returns_expected_shape() -> None:
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = b"%PDF-1.4 fake bytes"
    mock_response.text = ""
    mock_response.url = "https://example.com/guide.pdf"
    mock_response.headers = {"content-type": "application/pdf"}

    settings = Settings()

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_response
        with patch(
            "mcp.retrieval_server.integrations.page_fetch._extract_pdf_text",
            return_value=("Compliance guide text here.", "Compliance Guide"),
        ):
            result = await fetch_clean_text(
                "https://example.com/guide.pdf",
                request_id="req-pf-pdf",
                settings=settings,
            )

    assert result["extractor"] == "pdf"
    assert "Compliance guide text" in result["text"]
    assert result["title"] == "Compliance Guide"
    assert result["content_type"] == "application/pdf"


def _html_response(status_code: int, text: str, url: str) -> MagicMock:
    mock_response = MagicMock()
    mock_response.status_code = status_code
    mock_response.text = f"<html><body><p>{text}</p></body></html>"
    mock_response.url = url
    mock_response.headers = {"content-type": "text/html; charset=utf-8"}
    return mock_response


async def _fetch_with_extracted(response: MagicMock, extracted: str, settings: Settings) -> dict:
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = response
        with patch("trafilatura.extract", return_value=extracted):
            with patch("trafilatura.extract_metadata", return_value=None):
                return await fetch_clean_text(
                    str(response.url), request_id="req-pf-degraded", settings=settings
                )


@pytest.mark.asyncio
async def test_fetch_thin_200_is_degraded() -> None:
    settings = Settings().model_copy(update={"jina_reader_enabled": False})
    response = _html_response(200, "stub", "https://indiankanoon.org/doc/37788/")
    result = await _fetch_with_extracted(response, "Indian Kanoon site shell " * 10, settings)

    assert result["status_code"] == 200
    assert result["degraded"] is True


@pytest.mark.asyncio
async def test_fetch_blocked_403_is_degraded_with_status() -> None:
    settings = Settings().model_copy(update={"jina_reader_enabled": False})
    response = _html_response(403, "denied", "https://www.indiacode.nic.in/show-data?actid=1")
    result = await _fetch_with_extracted(response, "Request blocked.", settings)

    assert result["status_code"] == 403
    assert result["degraded"] is True


@pytest.mark.asyncio
async def test_fetch_long_200_is_not_degraded() -> None:
    settings = Settings().model_copy(update={"jina_reader_enabled": False})
    long_text = "Substantive judgment paragraph. " * 40
    response = _html_response(200, long_text, "https://indiankanoon.org/doc/1/")
    result = await _fetch_with_extracted(response, long_text, settings)

    assert result["status_code"] == 200
    assert result["degraded"] is False


@pytest.mark.asyncio
async def test_jina_reader_retries_without_bad_key() -> None:
    # An invalid JINA_API_KEY must not disable the reader — retry keyless.
    from mcp.retrieval_server.integrations.page_fetch import _jina_reader_fetch

    rejected = MagicMock()
    rejected.status_code = 401

    accepted = MagicMock()
    accepted.status_code = 200
    accepted.json.return_value = {
        "data": {
            "url": "https://www.indiacode.nic.in/handle/123456789/1978",
            "title": "The Act",
            "content": "Full statute text recovered without auth. " * 10,
        }
    }
    accepted.raise_for_status.return_value = None

    http_client = MagicMock()
    http_client.get = AsyncMock(side_effect=[rejected, accepted])

    result = await _jina_reader_fetch(
        "https://www.indiacode.nic.in/handle/123456789/1978",
        api_key="stale-invalid-key",
        http_client=http_client,
    )

    assert "Full statute text" in result["text"]
    assert result["status_code"] == 200
    # Second call must have dropped the Authorization header.
    second_headers = http_client.get.call_args_list[1].kwargs["headers"]
    assert "Authorization" not in second_headers


def test_rbi_is_trusted_domain() -> None:
    from mcp.retrieval_server.domain_policy import is_trusted_domain

    assert is_trusted_domain("https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx")
    assert is_trusted_domain("https://www.rbi.org.in/home.aspx")


@pytest.mark.asyncio
async def test_fetch_short_pdf_is_not_degraded() -> None:
    # Bot walls serve HTML, not valid PDFs — a short one-page order PDF is
    # genuine content and must not be flagged degraded.
    settings = Settings().model_copy(update={"jina_reader_enabled": False})
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = b"%PDF-1.4 fake bytes"
    mock_response.text = ""
    mock_response.url = "https://example.com/order.pdf"
    mock_response.headers = {"content-type": "application/pdf"}

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_response
        with patch(
            "mcp.retrieval_server.integrations.page_fetch._extract_pdf_text",
            return_value=("The appeal is dismissed. No order as to costs.", "Order"),
        ):
            result = await fetch_clean_text(
                "https://example.com/order.pdf",
                request_id="req-pf-short-pdf",
                settings=settings,
            )

    assert result["extractor"] == "pdf"
    assert result["degraded"] is False


@pytest.mark.asyncio
async def test_fetch_jina_upgrade_clears_degraded() -> None:
    settings = Settings().model_copy(update={"jina_reader_enabled": True})
    response = _html_response(403, "denied", "https://www.indiacode.nic.in/show-data?actid=1")
    upgraded_text = "Full statute text recovered via reader. " * 30
    jina_result = {
        "url": "https://www.indiacode.nic.in/show-data?actid=1",
        "title": "The Act",
        "text": upgraded_text,
        "published": None,
        "raw_html_len": len(upgraded_text),
        "content_type": "text/plain",
        "extractor": "jina_reader",
        "status_code": 200,
    }
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = response
        with patch("trafilatura.extract", return_value="Request blocked."):
            with patch("trafilatura.extract_metadata", return_value=None):
                with patch(
                    "mcp.retrieval_server.integrations.page_fetch._jina_reader_fetch",
                    new_callable=AsyncMock,
                    return_value=jina_result,
                ):
                    result = await fetch_clean_text(
                        "https://www.indiacode.nic.in/show-data?actid=1",
                        request_id="req-pf-upgrade",
                        settings=settings,
                    )

    assert result["extractor"] == "jina_reader"
    assert result["status_code"] == 200
    assert result["degraded"] is False
