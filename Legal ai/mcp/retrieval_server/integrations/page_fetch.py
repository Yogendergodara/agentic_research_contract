"""Fetch and extract clean text from web pages and PDFs."""



from __future__ import annotations



import asyncio

import time

from io import BytesIO

from typing import Any

from urllib.parse import unquote, urlparse



import httpx

import trafilatura

from pypdf import PdfReader



from mcp.retrieval_server.config import Settings

from mcp.retrieval_server.logging_setup import get_logger



logger = get_logger(__name__)



DEFAULT_USER_AGENT = "LegalAI-Fetcher/1.0 (contact@yourco.in)"

_JINA_READER_BASE = "https://r.jina.ai"
_JINA_MIN_TEXT_LEN = 200


async def _jina_reader_fetch(
    url: str,
    api_key: str = "",
    http_client: httpx.AsyncClient | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Fetch page content via Jina Reader API.

    Handles JS-rendered pages and returns clean markdown text.
    Returns same shape as fetch_clean_text(). Never raises — returns empty text on failure.
    """
    headers: dict[str, str] = {
        "Accept": "application/json",
        "X-Return-Format": "text",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    jina_url = f"{_JINA_READER_BASE}/{url}"
    empty: dict[str, Any] = {
        "url": url,
        "title": None,
        "text": "",
        "published": None,
        "raw_html_len": 0,
        "content_type": "text/plain",
        "extractor": "jina_reader",
    }

    try:
        client = http_client or httpx.AsyncClient()
        own_client = http_client is None
        try:
            response = await asyncio.wait_for(
                client.get(jina_url, headers=headers, timeout=timeout),
                timeout=timeout + 5,
            )
            response.raise_for_status()
        finally:
            if own_client:
                await client.aclose()

        data = response.json()
        payload = data.get("data") or {}
        text = payload.get("content") or ""
        return {
            "url": payload.get("url") or url,
            "title": payload.get("title") or None,
            "text": text,
            "published": None,
            "raw_html_len": len(text),
            "content_type": "text/plain",
            "extractor": "jina_reader",
        }

    except Exception as exc:
        logger.warning("jina reader fetch failed", url=url, error=type(exc).__name__, message=str(exc))
        return empty





def _is_pdf_url(url: str) -> bool:

    path = urlparse(url).path.lower()

    return path.endswith(".pdf")





def _is_pdf_response(content_type: str, url: str) -> bool:

    lowered = content_type.lower()

    return "application/pdf" in lowered or _is_pdf_url(url)





def _title_from_url(url: str) -> str:

    path = urlparse(url).path

    name = unquote(path.rsplit("/", 1)[-1])

    if name.lower().endswith(".pdf"):

        name = name[:-4]

    return name.replace("-", " ").replace("_", " ").strip() or url





def _extract_pdf_text(content: bytes) -> tuple[str, str | None]:

    """Extract text and optional title from PDF bytes. Handles truncated/malformed PDFs."""

    from pypdf.errors import PdfReadError, PdfStreamError

    title: str | None = None

    pages: list[str] = []

    try:

        reader = PdfReader(BytesIO(content), strict=False)

        if reader.metadata:

            raw_title = reader.metadata.get("/Title") or reader.metadata.title

            if raw_title and str(raw_title).strip():

                title = str(raw_title).strip()

        for page in reader.pages:

            try:

                pages.append(page.extract_text() or "")

            except Exception:

                continue

    except (PdfStreamError, PdfReadError) as exc:

        logger.warning("pdf stream error, returning partial content", error=str(exc))

    except Exception as exc:

        logger.warning("pdf extraction failed, returning partial content", error=str(exc))

    return "\n\n".join(part for part in pages if part.strip()), title





def _extract_html_text(html: str) -> tuple[str, str | None, str | None]:

    """Extract main text, title, and published date from HTML."""

    text = trafilatura.extract(html, include_comments=False) or ""

    meta = trafilatura.extract_metadata(html)

    title = getattr(meta, "title", None) if meta else None

    published = getattr(meta, "date", None) if meta else None

    return text, title, published





async def fetch_clean_text(

    url: str,

    request_id: str = "-",

    settings: Settings | None = None,

    http_client: httpx.AsyncClient | None = None,

) -> dict[str, Any]:

    """

    Fetch a URL and extract main text content from HTML or PDF.

    Returns {url, title, text, published, raw_html_len, content_type, extractor}.

    """

    from mcp.retrieval_server.config import get_settings



    cfg = settings or get_settings()

    user_agent = cfg.page_fetch_user_agent or DEFAULT_USER_AGENT

    timeout = cfg.external_timeout_seconds



    logger.info("fetching page", request_id=request_id, url=url)



    start = time.perf_counter()

    try:

        if http_client is not None:

            response = await http_client.get(

                url,

                headers={"User-Agent": user_agent, "Accept": "text/html,application/pdf,*/*"},

                follow_redirects=True,

                timeout=timeout,

            )

        else:

            async with httpx.AsyncClient(

                timeout=timeout,

                follow_redirects=True,

                headers={"User-Agent": user_agent, "Accept": "text/html,application/pdf,*/*"},

            ) as client:

                response = await client.get(url)



        content_type = response.headers.get("content-type", "")

        is_pdf = _is_pdf_response(content_type, str(response.url))



        if is_pdf:

            try:

                text, pdf_title = _extract_pdf_text(response.content)

            except Exception as exc:

                logger.warning(

                    "pdf extraction failed, using empty text",

                    request_id=request_id,

                    url=url,

                    error=str(exc),

                )

                text, pdf_title = "", None

            title = pdf_title or _title_from_url(str(response.url))

            published = None

            raw_len = len(response.content)

            extractor = "pdf"

        else:

            html = response.text

            text, title, published = _extract_html_text(html)

            raw_len = len(html)

            extractor = "html"



        duration_ms = int((time.perf_counter() - start) * 1000)



        logger.info(

            "page fetched",

            request_id=request_id,

            url=str(response.url),

            status=response.status_code,

            extractor=extractor,

            chars=len(text),

            duration_ms=duration_ms,

        )



        primary: dict[str, Any] = {

            "url": str(response.url),

            "title": title,

            "text": text,

            "published": published,

            "raw_html_len": raw_len,

            "content_type": content_type,

            "extractor": extractor,

        }

        # Upgrade via Jina Reader when primary text is too short (JS-rendered / paywalled)
        if len(text) < _JINA_MIN_TEXT_LEN and cfg.jina_reader_enabled:
            logger.info("primary text short, trying jina reader upgrade", request_id=request_id, url=url, chars=len(text))
            jina = await _jina_reader_fetch(url, api_key=cfg.jina_api_key, http_client=http_client, timeout=timeout)
            if len(jina["text"]) > len(text):
                return jina

        return primary



    except httpx.TimeoutException:

        duration_ms = int((time.perf_counter() - start) * 1000)

        logger.warning(

            "page fetch timeout",

            request_id=request_id,

            url=url,

            duration_ms=duration_ms,

        )

        if cfg.jina_reader_enabled:
            logger.info("primary fetch timed out, falling back to jina reader", request_id=request_id, url=url)
            return await _jina_reader_fetch(url, api_key=cfg.jina_api_key, http_client=http_client, timeout=timeout)

        raise



    except Exception as exc:

        duration_ms = int((time.perf_counter() - start) * 1000)

        logger.error(

            "page fetch failed",

            request_id=request_id,

            url=url,

            error=type(exc).__name__,

            message=str(exc),

            duration_ms=duration_ms,

            exc_info=True,

        )

        if cfg.jina_reader_enabled:
            logger.info("primary fetch failed, falling back to jina reader", request_id=request_id, url=url)
            return await _jina_reader_fetch(url, api_key=cfg.jina_api_key, http_client=http_client, timeout=timeout)

        raise


