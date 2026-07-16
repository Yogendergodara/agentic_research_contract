import json

CUSTOMS_ACT_SOURCE = """
Section 111 of the Customs Act, 1962 empowers customs officers to confiscate goods
if they are imported in contravention of provisions of the Act.
"""


def test_detect_hallucination_fully_grounded(client, mock_client):
    mock_client.queue_response(
        "detect_hallucination",
        json.dumps({"has_hallucination": False, "flagged_claims": []}),
    )
    response = client.post(
        "/tools/detect_hallucination",
        json={
            "generated_text": "Section 111 of the Customs Act concerns confiscation.",
            "source_context": CUSTOMS_ACT_SOURCE,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["has_hallucination"] is False
    assert data["flagged_claims"] == []


def test_detect_hallucination_flags_invented_fact(client, mock_client):
    mock_client.queue_response(
        "detect_hallucination",
        json.dumps(
            {
                "has_hallucination": True,
                "flagged_claims": [
                    {
                        "claim": "Section 415 IPC defines cheating.",
                        "reason": "Source context only discusses the Customs Act, not IPC Section 415.",
                    }
                ],
            }
        ),
    )
    response = client.post(
        "/tools/detect_hallucination",
        json={
            "generated_text": "Section 415 IPC defines cheating and applies to customs seizures.",
            "source_context": CUSTOMS_ACT_SOURCE,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["has_hallucination"] is True
    assert len(data["flagged_claims"]) == 1
    assert "415" in data["flagged_claims"][0]["claim"]
