import json

CUSTOMS_ACT_SOURCE = """
Section 111 of the Customs Act, 1962 empowers customs officers to confiscate goods
if they are imported in contravention of provisions of the Act. The section deals with
confiscation of improperly imported goods and penalties relating to customs duties.
"""

IPC_CLAIM = (
    "Section 415 of the Indian Penal Code defines cheating and applies to dishonest "
    "inducement to deliver property."
)


def test_verify_citation_matching_source(client, mock_client):
    mock_client.queue_response(
        "verify_citation",
        json.dumps(
            {
                "verified": True,
                "confidence": "high",
                "reasoning": "The source text explicitly discusses Section 111 of the Customs Act.",
                "quoted_support": "Section 111 of the Customs Act, 1962 empowers customs officers",
            }
        ),
    )
    response = client.post(
        "/tools/verify_citation",
        json={
            "source_text": CUSTOMS_ACT_SOURCE,
            "citation_claim": "Section 111 of the Customs Act relates to confiscation of goods.",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["verified"] is True
    assert data["confidence"] == "high"
    assert data["quoted_support"] is not None


def test_verify_citation_mismatched_customs_act_vs_ipc_415(client, mock_client):
    mock_client.queue_response(
        "verify_citation",
        json.dumps(
            {
                "verified": False,
                "confidence": "high",
                "reasoning": "The source discusses the Customs Act and does not mention IPC Section 415.",
                "quoted_support": None,
            }
        ),
    )
    response = client.post(
        "/tools/verify_citation",
        json={
            "source_text": CUSTOMS_ACT_SOURCE,
            "citation_claim": IPC_CLAIM,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["verified"] is False
    assert data["confidence"] == "high"
    assert data["quoted_support"] is None
    assert "customs" in data["reasoning"].lower() or "ipc" in data["reasoning"].lower()
