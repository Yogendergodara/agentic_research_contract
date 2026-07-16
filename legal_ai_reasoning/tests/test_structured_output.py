import json


def test_structured_output_valid_first_try(client, mock_client):
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
    }
    mock_client.queue_response(
        "structured_output",
        json.dumps({"answer": "42"}),
    )
    response = client.post(
        "/tools/structured_output",
        json={"prompt": "Return answer", "json_schema": schema, "model_tier": "fast"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["parsed"] == {"answer": "42"}
    assert len(mock_client.calls) == 1


def test_structured_output_invalid_then_retry(client, mock_client):
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "integer"}},
        "required": ["answer"],
    }
    mock_client.queue_response("structured_output", json.dumps({"answer": "not-int"}))
    mock_client.queue_response("structured_output_retry", json.dumps({"answer": 7}))

    response = client.post(
        "/tools/structured_output",
        json={"prompt": "Return answer", "json_schema": schema, "model_tier": "fast"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["parsed"] == {"answer": 7}
    assert len(mock_client.calls) == 2


def test_structured_output_still_invalid_after_retry(client, mock_client):
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "integer"}},
        "required": ["answer"],
    }
    mock_client.queue_response("structured_output", json.dumps({"answer": "bad"}))
    mock_client.queue_response("structured_output_retry", json.dumps({"answer": "still-bad"}))

    response = client.post(
        "/tools/structured_output",
        json={"prompt": "Return answer", "json_schema": schema, "model_tier": "fast"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert data["parsed"] is None
    assert data["validation_errors"]
