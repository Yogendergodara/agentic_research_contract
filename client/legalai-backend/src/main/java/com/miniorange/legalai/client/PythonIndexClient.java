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
    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private final JwtService jwtService;

    public PythonIndexClient(
            @Value("${document.mcp.url:http://localhost:8003}") String documentMcpUrl,
            ObjectMapper objectMapper,
            JwtService jwtService) {
        this.documentMcpUrl = documentMcpUrl;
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
            post("/tools/sync_policies", objectMapper.writeValueAsString(body), req.getTenantId());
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
     */
    public void deindex(String tenantId, String policyRef) {
        try {
            String json = objectMapper.writeValueAsString(Map.of(
                    "tenant_id", tenantId,
                    "policy_ref", policyRef));
            post("/tools/delete_policy", json, tenantId);
        } catch (Exception e) {
            log.warn("Failed to deindex policy {} from document-mcp: {}", policyRef, e.getMessage());
        }
    }

    private void post(String path, String json, String tenantId) throws Exception {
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
                .timeout(Duration.ofSeconds(120))
                .build();

        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 400) {
            throw new RuntimeException("document-mcp " + path + " returned HTTP " + response.statusCode() + ": " + response.body());
        }
    }
}
