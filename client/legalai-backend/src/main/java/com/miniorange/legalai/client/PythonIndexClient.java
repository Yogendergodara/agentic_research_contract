package com.miniorange.legalai.client;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.dto.IndexRequest;
import com.miniorange.legalai.dto.SyncPoliciesRequest;
import com.miniorange.legalai.service.JwtService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;

/**
 * HTTP client for document-mcp's policy indexing endpoints
 * (/tools/sync_policies, /tools/delete_policy).
 * All calls are synchronous and intended to run on virtual threads (syncExecutor).
 */
@Service
public class PythonIndexClient {

    private static final Logger log = LoggerFactory.getLogger(PythonIndexClient.class);

    private final String documentMcpUrl;
    private final Duration requestTimeout;
    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private final JwtService jwtService;

    public PythonIndexClient(
            @Value("${document.mcp.url:http://localhost:8003}") String documentMcpUrl,
            @Value("${document.mcp.timeout-seconds:300}") long timeoutSeconds,
            ObjectMapper objectMapper,
            JwtService jwtService) {
        this.documentMcpUrl = documentMcpUrl;
        this.requestTimeout = Duration.ofSeconds(Math.max(60, timeoutSeconds));
        this.objectMapper = objectMapper;
        this.jwtService = jwtService;
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(30))
                .build();
    }

    /**
     * Index a single document as a policy: document-mcp registers it under
     * policy_ref = docId (must be a UUID string), then chunks and embeds it.
     *
     * <p>After a successful HTTP 200 we validate the response: every policy in the
     * sync result must have {@code parent_count >= 1}. If the MCP returns 200 but
     * produced zero chunks (embedding/DB failure on the Python side), we throw so
     * that {@link com.miniorange.legalai.service.PolicyService#indexAsync} marks the
     * document ERROR instead of silently setting it INDEXED with an empty vector index.
     */
    public void index(IndexRequest req) {
        try {
            SyncPoliciesRequest body = SyncPoliciesRequest.builder()
                    .tenantId(req.getTenantId())
                    .policies(List.of(SyncPoliciesRequest.PolicyDoc.builder()
                            .documentId(req.getDocId())
                            .title(req.getTitle() != null ? req.getTitle() : "")
                            .text(req.getText())
                            .build()))
                    .replacePolicies(false)
                    .source("policy-upload")
                    .build();
            String responseBody = post("/tools/sync_policies", objectMapper.writeValueAsString(body), req.getTenantId());
            assertChunksIndexed(responseBody, req.getDocId());
        } catch (Exception e) {
            log.error("Failed to index doc {} in document-mcp: {}", req.getDocId(), e.getMessage());
            throw new RuntimeException("document-mcp index failed for " + req.getDocId(), e);
        }
    }

    /**
     * Send a tenant batch to document-mcp's /tools/sync_policies endpoint.
     * Replaces the per-document index calls with a single batched request.
     */
    public void syncPolicies(SyncPoliciesRequest request) {
        try {
            String json = objectMapper.writeValueAsString(request);
            post("/tools/sync_policies", json, request.getTenantId());
        } catch (Exception e) {
            log.error("Failed to sync_policies for tenant {}: {}", request.getTenantId(), e.getMessage());
            throw new RuntimeException("document-mcp sync_policies failed for tenant " + request.getTenantId(), e);
        }
    }

    /**
     * Tombstone a policy in document-mcp. policyRef must match the document_id
     * the document was indexed with (sync_policies uses it as policy_ref).
     * Idempotent on the MCP side (already-absent refs still return HTTP 2xx).
     * Throws on transport/HTTP failure so callers do not soft-delete while vectors remain searchable.
     */
    public void deindex(String tenantId, String policyRef) {
        try {
            String json = objectMapper.writeValueAsString(Map.of(
                    "tenant_id", tenantId,
                    "policy_ref", policyRef));
            post("/tools/delete_policy", json, tenantId);
        } catch (Exception e) {
            log.error("Failed to deindex policy {} from document-mcp: {}", policyRef, e.getMessage());
            throw new RuntimeException("document-mcp deindex failed for " + policyRef, e);
        }
    }

    /**
     * Verify the sync_policies response contains at least one chunk per policy.
     * Throws if any policy has parent_count == 0 so the caller sets ERROR status.
     */
    private void assertChunksIndexed(String responseBody, String docId) throws Exception {
        com.fasterxml.jackson.databind.JsonNode root = objectMapper.readTree(responseBody);
        com.fasterxml.jackson.databind.JsonNode policies = root.path("policies");
        if (policies.isMissingNode() || !policies.isArray() || policies.isEmpty()) {
            throw new RuntimeException(
                    "document-mcp sync_policies response missing 'policies' array for doc " + docId);
        }
        for (com.fasterxml.jackson.databind.JsonNode policy : policies) {
            int parentCount = policy.path("parent_count").asInt(-1);
            if (parentCount < 1) {
                String ref = policy.path("document_id").asText(docId);
                log.error("document-mcp indexed doc {} but produced 0 chunks (parent_count={}); marking ERROR", ref, parentCount);
                throw new RuntimeException(
                        "document-mcp indexed doc " + ref + " but produced 0 chunks — embedding/DB failure on MCP side");
            }
        }
        log.debug("sync_policies verified chunks for doc {}", docId);
    }

    /** Returns the response body so callers can validate it. */
    private String post(String path, String json, String tenantId) throws Exception {
        // No single interactive "acting user" for these calls (uploads, background
        // sync jobs) — mint a per-tenant service identity, scoped by tenant_id like
        // every other internal token (never role=super_admin, so tenant scoping in
        // document-mcp's auth.py still applies).
        String token = jwtService.generateInternalServiceToken("system:" + tenantId, tenantId);

        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(documentMcpUrl + path))
                .header("Content-Type", "application/json")
                .header("Authorization", "Bearer " + token)
                .POST(HttpRequest.BodyPublishers.ofString(json, StandardCharsets.UTF_8))
                .timeout(requestTimeout)
                .build();

        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 400) {
            throw new RuntimeException("document-mcp " + path + " returned HTTP " + response.statusCode() + ": " + response.body());
        }
        return response.body();
    }
}
