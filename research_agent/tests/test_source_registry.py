"""Tests for structured source registry helpers."""

from deep_research_from_scratch.retrieval_bridge import format_retrieval_results
from deep_research_from_scratch.source_registry import (
    RetrievedSource,
    build_verification_corpus,
    canonicalize_legal_url,
    classify_authority_tier,
    extract_case_names,
    extract_citations,
    filter_citable_sources,
    format_writer_source_registry,
    is_blocked_fetch_content,
    is_direct_legal_document_url,
    is_paywall_url,
    merge_retrieved_sources,
    normalize_search_hit,
    normalize_url,
    source_from_fetch,
    sources_from_search_hits,
)


def test_normalize_url_strips_trailing_slash():
    assert normalize_url("https://indiankanoon.org/doc/123/") == normalize_url(
        "https://indiankanoon.org/doc/123"
    )


def test_canonicalize_indiankanoon_doc_url():
    assert (
        canonicalize_legal_url("https://indiankanoon.org/doc/123456")
        == "https://indiankanoon.org/doc/123456/"
    )
    assert (
        canonicalize_legal_url("https://indiankanoon.org/docfragment/999/?formInput=x")
        == "https://indiankanoon.org/doc/999/"
    )


def test_canonicalize_rejects_indiankanoon_search_page():
    assert canonicalize_legal_url("https://indiankanoon.org/search/?formInput=murder") == ""
    assert is_direct_legal_document_url("https://indiankanoon.org/search/?formInput=x") is False


def test_canonicalize_rejects_indiacode_browse_and_bare_host():
    assert canonicalize_legal_url("https://www.indiacode.nic.in/") == ""
    assert canonicalize_legal_url("https://www.indiacode.nic.in/browse") == ""


def test_canonicalize_keeps_indiacode_show_data():
    url = "https://www.indiacode.nic.in/show-data?actid=AC_CEN_5_23&sectionId=1"
    assert canonicalize_legal_url(url) == url


def test_canonicalize_passes_through_unknown_hosts():
    assert (
        canonicalize_legal_url("https://example.com/article")
        == "https://example.com/article"
    )


def test_sources_from_search_hits_drops_search_pages():
    hits = [
        {"url": "https://indiankanoon.org/doc/1/", "title": "Doc", "text_snippet": "s"},
        {"url": "https://indiankanoon.org/search/?formInput=x", "title": "Search", "text_snippet": "s"},
    ]
    sources = sources_from_search_hits(hits)
    assert len(sources) == 1
    assert sources[0].url == "https://indiankanoon.org/doc/1/"


def test_filter_citable_excludes_search_pages():
    sources = [
        RetrievedSource(
            url="https://indiankanoon.org/search/?formInput=x",
            title="Search results",
            fetched=True,
            source_type="indiankanoon",
        )
    ]
    assert filter_citable_sources(sources, require_usable=False) == []


def test_source_from_fetch_canonicalizes_landed_url():
    src = source_from_fetch(
        "https://indiankanoon.org/search/?formInput=x",
        {
            "full_text": "Full judgment text long enough to pass the blocked and thin-content checks. " * 10,
            "title": "Resolved Doc",
            "url": "https://indiankanoon.org/doc/777/",
        },
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.url == "https://indiankanoon.org/doc/777/"


def test_classify_authority_tier_primary_for_indian_kanoon():
    tier = classify_authority_tier(
        "https://indiankanoon.org/doc/123/",
        {"backend": "indiankanoon"},
    )
    assert tier == "primary"


def test_classify_authority_tier_unknown_for_blog():
    tier = classify_authority_tier("https://www.lawsikho.com/blog/murder-law")
    assert tier == "unknown"


def test_sources_from_search_hits():
    hits = [
        {
            "url": "https://indiankanoon.org/doc/1/",
            "title": "Test Case",
            "text_snippet": "snippet",
            "metadata": {"citation": "2024 INSC 1", "backend": "indiankanoon"},
        }
    ]
    sources = sources_from_search_hits(hits)
    assert len(sources) == 1
    assert sources[0].citation == "2024 INSC 1"
    assert sources[0].authority_tier == "primary"
    assert sources[0].fetched is False


def test_sources_from_search_hits_accepts_retrieved_source_models():
    """Regression: recovery/cache paths must not call .get() on model objects."""
    hits = [
        RetrievedSource(
            url="https://indiankanoon.org/doc/99/",
            title="Model Hit",
            excerpt="ratio from judgment",
            authority_tier="primary",
            citation="2024 INSC 9",
            source_type="indiankanoon",
        )
    ]
    sources = sources_from_search_hits(hits)
    assert len(sources) == 1
    assert sources[0].title == "Model Hit"
    assert "ratio" in sources[0].excerpt


def test_format_retrieval_results_accepts_platform_retrieval_result_shape():
    class _RetrievalResult:
        def model_dump(self):
            return {
                "url": "https://indiankanoon.org/doc/2/",
                "title": "Platform Hit",
                "content": "snippet via content field",
                "citation": "2024 INSC 2",
                "metadata": {},
            }

    text = format_retrieval_results([_RetrievalResult()])
    assert "Platform Hit" in text
    assert "snippet via content field" in text


def test_normalize_search_hit_dict_passthrough():
    hit = {"url": "https://example.com", "title": "x"}
    assert normalize_search_hit(hit) is hit


def test_source_from_fetch():
    src = source_from_fetch(
        "https://indiankanoon.org/doc/1/",
        {
            "full_text": "Virsa Singh v State of Punjab held that the injury must be intended... " * 12,
            "title": "Virsa Singh",
        },
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.fetched is True
    assert "Virsa Singh" in src.excerpt


def test_source_from_fetch_thin_content_not_counted_as_fetched():
    # 311-char bot-block stub from indiankanoon: passes the marker check but must
    # not become a fetched, citable source.
    src = source_from_fetch(
        "https://indiankanoon.org/doc/37788/",
        {"full_text": "Indian Kanoon - search engine for Indian law. " * 6, "title": "Doc"},
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.fetched is False
    assert src.access_denied is False
    assert src.excerpt == ""


def test_source_from_fetch_degraded_blocked_status_is_access_denied():
    src = source_from_fetch(
        "https://www.indiacode.nic.in/show-data?actid=1",
        {
            "full_text": "Access to this page has been denied by the origin server security policy.",
            "title": "403 Forbidden",
            "metadata": {"backend": "page_fetch", "degraded": True, "status_code": 403},
        },
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.access_denied is True
    assert src.fetched is False


def test_source_from_fetch_429_is_transient_not_access_denied():
    # Rate limits are transient: the source must stay registered (snippet-only)
    # so the search-hit snippet remains citable, not be killed via access_denied.
    src = source_from_fetch(
        "https://indiankanoon.org/doc/500/",
        {
            "full_text": "Too many requests received from your network, please retry after a while.",
            "title": "Rate limited",
            "metadata": {"backend": "page_fetch", "degraded": True, "status_code": 429},
        },
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.access_denied is False
    assert src.fetched is False


def test_source_from_fetch_degraded_flag_alone_not_fetched():
    # Server-side degraded flag wins even when the text is long (e.g. boilerplate
    # that trafilatura extracted from an interstitial).
    src = source_from_fetch(
        "https://example.com/page",
        {
            "full_text": "Some extracted boilerplate that happens to be fairly long. " * 12,
            "title": "Page",
            "metadata": {"backend": "page_fetch", "degraded": True, "status_code": 200},
        },
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.fetched is False
    assert src.access_denied is False


def test_merge_keeps_specific_title_over_generic_fetched_title():
    # Search hit carries the real document title; the later fetch of the same URL
    # returns Indian Kanoon's generic site <title>. The merge must NOT regress.
    search_hit = RetrievedSource(
        url="https://indiankanoon.org/doc/1560742/",
        title="Section 302 in The Indian Penal Code, 1860",
        fetched=False,
        source_type="indiankanoon",
    )
    fetched = RetrievedSource(
        url="https://indiankanoon.org/doc/1560742/",
        title="Indian Kanoon - Search engine for Indian Law",
        fetched=True,
        excerpt="full judgment text long enough to be usable",
        source_type="indiankanoon",
    )
    merged = merge_retrieved_sources([search_hit], [fetched])
    assert len(merged) == 1
    assert merged[0].title == "Section 302 in The Indian Penal Code, 1860"
    assert merged[0].fetched is True


def test_merge_adopts_specific_title_when_existing_is_generic():
    generic_first = RetrievedSource(
        url="https://indiankanoon.org/doc/1560742/",
        title="Indian Kanoon - Search engine for Indian Law",
        fetched=True,
        source_type="indiankanoon",
    )
    specific = RetrievedSource(
        url="https://indiankanoon.org/doc/1560742/",
        title="Kharak Singh v State of UP",
        fetched=False,
        source_type="indiankanoon",
    )
    merged = merge_retrieved_sources([generic_first], [specific])
    assert len(merged) == 1
    assert merged[0].title == "Kharak Singh v State of UP"


def test_merge_retrieved_sources_prefers_fetched_excerpt():
    existing = RetrievedSource(
        url="https://indiankanoon.org/doc/1/",
        title="Case",
        fetched=False,
        excerpt="short",
    )
    incoming = RetrievedSource(
        url="https://indiankanoon.org/doc/1/",
        title="Case",
        fetched=True,
        excerpt="much longer fetched excerpt text",
    )
    merged = merge_retrieved_sources([existing], [incoming])
    assert len(merged) == 1
    assert merged[0].fetched is True
    assert "longer" in merged[0].excerpt


def test_build_verification_corpus_includes_raw_notes_and_sources():
    corpus = build_verification_corpus(
        notes=["compressed note"],
        raw_notes=["raw fetch output with (1973) 4 SCC 225"],
        sources=[
            RetrievedSource(
                url="https://indiankanoon.org/doc/1/",
                title="SCC case",
                fetched=True,
                excerpt="Virsa Singh v State of Punjab",
            )
        ],
    )
    assert "compressed note" in corpus
    assert "(1973) 4 SCC 225" in corpus
    assert "Virsa Singh" in corpus


def test_extract_case_names():
    text = "As held in Virsa Singh v State of Punjab, murder requires intention."
    names = extract_case_names(text)
    assert any("VIRSA SINGH" in name for name in names)


def test_extract_citations():
    text = "See (1973) 4 SCC 225 and 2024 INSC 1."
    citations = extract_citations(text)
    assert "(1973) 4 SCC 225" in citations
    assert "2024 INSC 1" in citations


def test_format_writer_source_registry():
    sources = [
        RetrievedSource(
            url="https://indiankanoon.org/doc/1/",
            title="Virsa Singh v State of Punjab",
            authority_tier="primary",
            fetched=True,
            citation="(1958) SCR 149",
            excerpt="Murder ingredients test.",
        )
    ]
    text = format_writer_source_registry(sources)
    assert "[1]" in text
    assert "FETCHED" in text
    assert "indiankanoon.org" in text


def test_redact_fabricated_citations():
    from deep_research_from_scratch.source_registry import redact_fabricated_citations

    report = "See AIR 1973 SC 1461 for the rule."
    redacted = redact_fabricated_citations(report, ["AIR 1973 SC 1461"])
    assert "AIR 1973 SC 1461" not in redacted
    assert "CITATION REMOVED" in redacted


def test_is_paywall_url():
    assert is_paywall_url("https://www.manupatra.com/doc/123")
    assert is_paywall_url("https://www.scconline.com/case/1")
    assert not is_paywall_url("https://indiankanoon.org/doc/1/")


def test_filter_citable_sources_excludes_unfetched_paywall():
    sources = [
        RetrievedSource(
            url="https://indiankanoon.org/doc/1/",
            title="Good case",
            fetched=True,
        ),
        RetrievedSource(
            url="https://www.manupatra.com/doc/2/",
            title="Paywall snippet",
            fetched=False,
        ),
        RetrievedSource(
            url="https://www.jstor.org/stable/123",
            title="JSTOR snippet",
            fetched=False,
        ),
    ]
    citable = filter_citable_sources(sources)
    urls = {s.url for s in citable}
    assert "https://indiankanoon.org/doc/1/" in urls
    assert "https://www.manupatra.com/doc/2/" in urls
    assert "https://www.jstor.org/stable/123" not in urls


def test_sources_from_search_hits_drops_restricted_domains():
    hits = [
        {"url": "https://indiankanoon.org/doc/1/", "title": "Doc", "text_snippet": "s"},
        {"url": "https://www.reddit.com/r/legaladvice", "title": "Forum", "text_snippet": "s"},
        {"url": "https://lawrato.com/divorce", "title": "Lawrato", "text_snippet": "s"},
        {"url": "https://livelaw.in/news/case", "title": "News", "text_snippet": "s"},
    ]
    sources = sources_from_search_hits(hits)
    urls = {s.url for s in sources}
    assert "https://indiankanoon.org/doc/1/" in urls
    assert "https://livelaw.in/news/case" in urls
    assert not any("reddit.com" in u for u in urls)
    assert not any("lawrato.com" in u for u in urls)


def test_source_from_fetch_marks_access_denied():
    src = source_from_fetch(
        "https://www.manupatra.com/doc/1/",
        {"full_text": "Sign in to continue reading", "title": "Paywalled"},
        excerpt_limit=1000,
    )
    assert src is not None
    assert src.access_denied is True
    assert src.fetched is False


def test_is_blocked_fetch_content():
    assert is_blocked_fetch_content("")
    assert is_blocked_fetch_content("Sign in to continue")
    assert not is_blocked_fetch_content("Virsa Singh v State of Punjab held that murder requires intention.")


def test_merge_blocked_fetch_keeps_snippet_source_citable():
    """A 403'd fetch must not un-cite a source whose search snippet is intact."""
    search_hit = RetrievedSource(
        url="https://www.indiacode.nic.in/handle/123456789/2189",
        title="Negotiable Instruments Act - Section 138",
        excerpt="138. Dishonour of cheque for insufficiency of funds in the account...",
        authority_tier="primary",
        fetched=False,
        source_type="indiacode",
    )
    blocked_fetch = RetrievedSource(
        url="https://www.indiacode.nic.in/handle/123456789/2189",
        title="403 Forbidden",
        excerpt="",
        authority_tier="primary",
        fetched=False,
        access_denied=True,
        source_type="indiacode",
    )
    merged = merge_retrieved_sources([search_hit], [blocked_fetch])
    assert len(merged) == 1
    assert merged[0].access_denied is False
    assert "Dishonour of cheque" in merged[0].excerpt
    assert merged[0].fetched is False
    # And such a source must survive the citable filter.
    assert filter_citable_sources(merged, require_usable=False)


def test_merge_blocked_fetch_without_snippet_stays_access_denied():
    fetch_only = RetrievedSource(
        url="https://www.mca.gov.in/blocked-page",
        title="403",
        excerpt="",
        authority_tier="primary",
        fetched=False,
        access_denied=True,
        source_type="web",
    )
    merged = merge_retrieved_sources([fetch_only], [])
    assert merged[0].access_denied is True
    assert filter_citable_sources(merged) == []
