import json

from legal_ai_reasoning.tools.summarize import CHUNK_THRESHOLD_CHARS


def test_summarize_short_text_single_pass(client, mock_client):
    mock_client.queue_response(
        "summarize",
        json.dumps({"summary": "Short summary", "key_points": ["Point A"]}),
    )
    response = client.post(
        "/tools/summarize",
        json={
            "source_type": "raw_text",
            "content": "This is a short legal note about Section 27.",
            "length": "brief",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["summary"] == "Short summary"
    assert data["key_points"] == ["Point A"]
    assert len(mock_client.calls) == 1


def test_summarize_long_text_uses_chunking_and_reduce(client, mock_client):
    long_content = "A" * (CHUNK_THRESHOLD_CHARS + 1000)
    mock_client.queue_response(
        "summarize",
        json.dumps({"summary": "Chunk one", "key_points": ["C1"]}),
    )
    mock_client.queue_response(
        "summarize",
        json.dumps({"summary": "Chunk two", "key_points": ["C2"]}),
    )
    mock_client.queue_response(
        "summarize_reduce",
        json.dumps({"summary": "Final merged summary", "key_points": ["Merged"]}),
    )

    response = client.post(
        "/tools/summarize",
        json={
            "source_type": "uploaded_document",
            "content": long_content,
            "length": "detailed",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["summary"] == "Final merged summary"
    assert len(mock_client.calls) >= 3


def test_summarize_focus_changes_prompt(client, mock_client):
    mock_client.queue_response(
        "summarize",
        json.dumps({"summary": "Risk focused", "key_points": ["Risk clause"]}),
    )
    response = client.post(
        "/tools/summarize",
        json={
            "source_type": "raw_text",
            "content": "Contract with indemnity and payment terms.",
            "length": "brief",
            "focus": "risk clauses only",
        },
    )
    assert response.status_code == 200
    assert "risk clauses only" in mock_client.calls[0]["prompt"].lower()
