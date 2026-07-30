"""HTTP client for document-mcp (platform integration)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from document_core.schemas.chunk import (
    DocumentKind,
    GetSectionRequest,
    GroundingCheckRequest,
    GroundingCheckResult,
    IndexedChunk,
    IngestRequest,
    IngestResult,
    ListSectionsRequest,
    RetrievalHit,
    SearchRequest,
)
from document_core.schemas.policy_catalog import CatalogSearchHit, CatalogSearchRequest
from legal_ai_platform.mcp.base_client import BaseMCPClient


class DocumentMCPClient(BaseMCPClient):
    """Typed client for document-mcp /tools/* endpoints."""

    server_name = "document-mcp"

    async def ingest_document(self, request: IngestRequest) -> IngestResult:
        data = await self._post("/tools/ingest_document", request.model_dump(mode="json"))
        return IngestResult.model_validate(data)

    async def index_policy(self, request: IngestRequest, *, timeout: float | None = None) -> IngestResult:
        data = await self._post("/tools/index_policy", request.model_dump(mode="json"), timeout=timeout)
        return IngestResult.model_validate(data)

    async def sync_policies(self, request, *, timeout: float | None = None):
        from document_core.schemas.policy_sync import SyncPoliciesRequest, SyncPoliciesResponse

        payload = (
            request
            if isinstance(request, SyncPoliciesRequest)
            else SyncPoliciesRequest.model_validate(request)
        )
        data = await self._post(
            "/tools/sync_policies",
            payload.model_dump(mode="json"),
            timeout=timeout,
        )
        return SyncPoliciesResponse.model_validate(data)

    async def search_contract(self, request: SearchRequest) -> list[RetrievalHit]:
        data = await self._post("/tools/search_contract", request.model_dump(mode="json"))
        return [RetrievalHit.model_validate(hit) for hit in data.get("results", [])]

    async def search_policy(self, request: SearchRequest) -> list[RetrievalHit]:
        data = await self._post("/tools/search_policy", request.model_dump(mode="json"))
        return [RetrievalHit.model_validate(hit) for hit in data.get("results", [])]

    async def search_policy_recall(self, request: SearchRequest) -> list[RetrievalHit]:
        data = await self._post("/tools/search_policy_recall", request.model_dump(mode="json"))
        return [RetrievalHit.model_validate(hit) for hit in data.get("results", [])]

    async def search_policy_fts(self, request: SearchRequest) -> list[RetrievalHit]:
        data = await self._post("/tools/search_policy_fts", request.model_dump(mode="json"))
        return [RetrievalHit.model_validate(hit) for hit in data.get("results", [])]

    async def search_policy_by_categories(
        self,
        request: SearchRequest,
        *,
        categories: list[str],
    ) -> list[RetrievalHit]:
        payload = request.model_dump(mode="json")
        payload["metadata"] = {**(payload.get("metadata") or {}), "categories": categories}
        data = await self._post("/tools/search_policy_by_categories", payload)
        return [RetrievalHit.model_validate(hit) for hit in data.get("results", [])]

    async def list_policy_ids_by_categories(
        self,
        tenant_id: str,
        categories: list[str],
        *,
        contract_type: str | None = None,
        expected_index_generation: int | None = None,
    ) -> list[UUID]:
        payload: dict[str, Any] = {
            "tenant_id": tenant_id,
            "categories": categories,
            "contract_type": contract_type,
        }
        if expected_index_generation is not None:
            payload["expected_index_generation"] = int(expected_index_generation)
        data = await self._post("/tools/list_policy_ids_by_categories", payload)
        return [UUID(doc_id) for doc_id in data.get("document_ids", [])]

    async def probe_search_metadata_capability(self, *, tenant_id: str = "e2e-demo") -> None:
        """Raise ``RuntimeError`` when document-mcp lacks metadata category search."""
        health_data = await self.health()
        capabilities = list(health_data.get("capabilities") or [])
        if "search_request_metadata" not in capabilities:
            raise RuntimeError(
                "document-mcp does not support SearchRequest.metadata — likely a stale process"
            )

        payload = SearchRequest(
            tenant_id=tenant_id, query="preflight-probe", top_k=1
        ).model_dump(mode="json")
        payload["metadata"] = {**(payload.get("metadata") or {}), "categories": []}
        async with self._acquire_client() as client:
            response = await client.post(
                f"{self.base_url}/tools/search_policy_by_categories",
                json=payload,
                headers=self._request_headers(),
            )
        if response.status_code >= 400:
            body = (response.text or "").lower()
            if "metadata" in body:
                raise RuntimeError(
                    "document-mcp does not support SearchRequest.metadata — likely a stale process"
                )
            raise RuntimeError(
                "document-mcp category search probe failed "
                f"({response.status_code}): {response.text[:300]}"
            )

    async def search_policy_catalog(self, request: CatalogSearchRequest) -> list[CatalogSearchHit]:
        data = await self._post("/tools/search_policy_catalog", request.model_dump(mode="json"))
        return [CatalogSearchHit.model_validate(hit) for hit in data.get("results", [])]

    async def list_sections(self, request: ListSectionsRequest) -> list[IndexedChunk]:
        data = await self._post("/tools/list_sections", request.model_dump(mode="json"))
        return [IndexedChunk.model_validate(item) for item in data.get("sections", [])]

    async def list_policies(self, tenant_id: str) -> list[UUID]:
        data = await self._post(
            "/tools/list_policies",
            {"tenant_id": tenant_id, "kind": DocumentKind.POLICY.value},
        )
        return [UUID(doc_id) for doc_id in data.get("document_ids", [])]

    async def get_section(self, request: GetSectionRequest) -> IndexedChunk | None:
        url = f"{self.base_url}/tools/get_section"
        async with self._acquire_client() as client:
            response = await client.post(
                url, json=request.model_dump(mode="json"), headers=self._request_headers()
            )
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return IndexedChunk.model_validate(response.json())

    async def verify_quote(self, request: GroundingCheckRequest) -> GroundingCheckResult:
        data = await self._post("/tools/verify_quote", request.model_dump(mode="json"))
        return GroundingCheckResult.model_validate(data)

    async def verify_policy_quote(self, request: GroundingCheckRequest) -> GroundingCheckResult:
        data = await self._post("/tools/verify_policy_quote", request.model_dump(mode="json"))
        return GroundingCheckResult.model_validate(data)

    async def register_policy(self, request, *, timeout: float | None = None) -> Any:
        from document_core.schemas.registry import PolicyRegistryRecord, RegisterPolicyRequest

        payload = request if isinstance(request, RegisterPolicyRequest) else RegisterPolicyRequest.model_validate(request)
        data = await self._post("/tools/register_policy", payload.model_dump(mode="json"), timeout=timeout)
        return PolicyRegistryRecord.model_validate(data)

    async def register_contract(self, request) -> Any:
        from document_core.schemas.registry import PolicyRegistryRecord, RegisterContractRequest

        payload = (
            request
            if isinstance(request, RegisterContractRequest)
            else RegisterContractRequest.model_validate(request)
        )
        data = await self._post("/tools/register_contract", payload.model_dump(mode="json"))
        return PolicyRegistryRecord.model_validate(data)

    async def list_policy_registry(
        self,
        tenant_id: str,
        *,
        kind: str | None = None,
        index_status: str | None = None,
        expected_index_generation: int | None = None,
    ):
        from document_core.schemas.registry import ListPolicyRegistryResponse

        payload: dict[str, Any] = {"tenant_id": tenant_id}
        if kind is not None:
            payload["kind"] = kind
        if index_status is not None:
            payload["index_status"] = index_status
        if expected_index_generation is not None:
            payload["expected_index_generation"] = int(expected_index_generation)
        data = await self._post("/tools/list_policy_registry", payload)
        return ListPolicyRegistryResponse.model_validate(data)

    async def get_policy_by_ref(self, tenant_id: str, policy_ref: str):
        from document_core.schemas.registry import GetPolicyByRefRequest, PolicyRegistryRecord

        data = await self._post(
            "/tools/get_policy_by_ref",
            GetPolicyByRefRequest(tenant_id=tenant_id, policy_ref=policy_ref).model_dump(mode="json"),
        )
        return PolicyRegistryRecord.model_validate(data)

    async def delete_policy(self, tenant_id: str, policy_ref: str):
        from document_core.schemas.registry import DeletePolicyRequest, DeletePolicyResult

        data = await self._post(
            "/tools/delete_policy",
            DeletePolicyRequest(tenant_id=tenant_id, policy_ref=policy_ref).model_dump(mode="json"),
        )
        return DeletePolicyResult.model_validate(data)

    async def get_index_state(self, tenant_id: str):
        from document_core.schemas.index_generation import IndexStateResponse

        data = await self._post("/tools/get_index_state", {"tenant_id": tenant_id})
        return IndexStateResponse.model_validate(data)

    async def acquire_index_lease(
        self,
        *,
        tenant_id: str,
        review_id: str,
        ttl_seconds: int = 3600,
        expected_index_generation: int | None = None,
    ):
        from document_core.schemas.index_generation import IndexLeaseResponse

        payload: dict[str, Any] = {
            "tenant_id": tenant_id,
            "review_id": review_id,
            "ttl_seconds": ttl_seconds,
        }
        if expected_index_generation is not None:
            payload["expected_index_generation"] = expected_index_generation
        data = await self._post("/tools/acquire_index_lease", payload)
        return IndexLeaseResponse.model_validate(data)

    async def heartbeat_index_lease(
        self,
        *,
        tenant_id: str,
        review_id: str,
        ttl_seconds: int = 3600,
    ):
        from document_core.schemas.index_generation import IndexLeaseResponse

        data = await self._post(
            "/tools/heartbeat_index_lease",
            {
                "tenant_id": tenant_id,
                "review_id": review_id,
                "ttl_seconds": ttl_seconds,
            },
        )
        return IndexLeaseResponse.model_validate(data)

    async def release_index_lease(self, *, tenant_id: str, review_id: str) -> dict[str, Any]:
        return await self._post(
            "/tools/release_index_lease",
            {"tenant_id": tenant_id, "review_id": review_id},
        )

    # review_agent's own client exposes aclose(); the platform base client uses close().
    async def aclose(self) -> None:
        await self.close()
