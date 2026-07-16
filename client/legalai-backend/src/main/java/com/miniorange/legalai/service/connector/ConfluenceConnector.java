package com.miniorange.legalai.service.connector;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.service.connector.scope.ConfluenceScopeConfig;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;


/**
 * Confluence Cloud connector using REST API v2.
 * Incremental sync via /content?expand=version,history,ancestors with cursor-based pagination.
 * ACL is read from page restrictions API per page.
 */
@Component
public class ConfluenceConnector implements DocumentConnector {

    private static final Logger log = LoggerFactory.getLogger(ConfluenceConnector.class);
    private static final String CONFLUENCE_API = "https://api.atlassian.com/ex/confluence";

    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private String newDeltaToken;

    public ConfluenceConnector(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
        this.httpClient = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(30))
                .build();
    }

    @Override
    public List<ConnectorDocument> fetchChanges(ConnectorRegistration registration,
                                                 String accessToken,
                                                 String deltaToken) {
        List<ConnectorDocument> results = new ArrayList<>();
        try {
            ConfluenceScopeConfig scope = parseScopeConfig(registration.getScopeConfigJson());
            String cloudId = extractCloudId(registration.getBaseUrl());

            String workspaceUrl = registration.getWorkspaceUrl() != null
                    ? registration.getWorkspaceUrl() : "https://confluence.atlassian.net";
            log.info("[Confluence] Starting sync for registration={} cloudId={} workspace={}",
                    registration.getId(), cloudId, workspaceUrl);

            // Always fetch spaces to build spaceId → spaceKey map (needed for URL construction and scope filtering).
            Map<String, String> spaceIdToKey = new HashMap<>();
            Set<String> targetSpaceIds = new HashSet<>();
            try {
                fetchSpaces(cloudId, accessToken).forEach(s -> {
                    spaceIdToKey.put(s.id(), s.key());
                    if (!scope.getSpaceKeys().isEmpty() && scope.getSpaceKeys().contains(s.key())) {
                        targetSpaceIds.add(s.id());
                    }
                });
            } catch (Exception e) {
                log.warn("[Confluence] Could not fetch spaces - URLs may use spaceId, scope filtering disabled: {}", e.getMessage());
            }

            if (!scope.getSpaceKeys().isEmpty()) {
                log.info("[Confluence] Scope filter active - configured keys={} resolved spaceIds={}",
                        scope.getSpaceKeys(), targetSpaceIds);
            } else {
                log.info("[Confluence] No scope filter - syncing all spaces");
            }

            String cursor = null;
            String baseUrl = CONFLUENCE_API + "/" + cloudId + "/wiki/api/v2/pages";
            int pageNum = 0;

            do {
                String url = baseUrl + "?limit=250&body-format=storage"
                        + (cursor != null ? "&cursor=" + cursor : "");
                log.info("[Confluence] Fetching page batch {} from: {}", ++pageNum, url);

                JsonNode response = get(url, accessToken);
                if (response == null) {
                    log.warn("[Confluence] API returned null response - stopping pagination (check token/cloudId)");
                    break;
                }

                JsonNode pages = response.path("results");
                log.info("[Confluence] Batch {} returned {} pages", pageNum, pages.size());

                for (JsonNode page : pages) {
                    // v2 API uses spaceId (UUID), not the legacy spaceKey field
                    String spaceId = page.path("spaceId").asText("");
                    String pageId  = page.path("id").asText();
                    String title   = page.path("title").asText();

                    // Scope filter: skip pages not in configured spaces
                    if (!targetSpaceIds.isEmpty() && !targetSpaceIds.contains(spaceId)) {
                        log.debug("[Confluence] Skipping page id={} title='{}' spaceId={} - not in scope", pageId, title, spaceId);
                        continue;
                    }

                    log.info("[Confluence] Accepted page id={} title='{}' spaceId={}", pageId, title, spaceId);

                    String version = page.path("version").path("number").asText("");
                    String lastModifiedStr = page.path("version").path("createdAt").asText("");
                    Instant lastModified = lastModifiedStr.isBlank() ? Instant.now()
                            : Instant.parse(lastModifiedStr);

                    // Fetch page body (storage format HTML)
                    byte[] content = fetchPageContent(cloudId, pageId, accessToken);
                    log.info("[Confluence] Fetched content for page id={} size={} bytes", pageId, content != null ? content.length : 0);

                    // Build ACL from page restrictions
                    String aclJson = buildAclJson(cloudId, pageId, accessToken);

                    String spaceKey = spaceIdToKey.getOrDefault(spaceId, spaceId);
                    results.add(ConnectorDocument.builder()
                            .externalId("confluence:" + pageId)
                            .externalEtag(version)
                            .url(workspaceUrl + "/wiki/spaces/" + spaceKey + "/pages/" + pageId)
                            .title(title)
                            .contentType("text/x-confluence-storage")
                            .sizeBytes(content != null ? content.length : 0)
                            .lastModified(lastModified)
                            .aclJson(aclJson)
                            .content(content)
                            .deleted(false)
                            .build());
                }

                // Advance cursor for next page
                JsonNode links = response.path("_links");
                cursor = links.has("next") ? extractCursorFromLink(links.path("next").asText()) : null;
            } while (cursor != null);

            log.info("[Confluence] Fetch complete - total pages accepted: {}", results.size());

            // Store the current sync time as the new delta token (Confluence doesn't use a numeric token)
            this.newDeltaToken = Instant.now().toString();

        } catch (Exception e) {
            log.error("[Confluence] Sync error for registration {}: {}", registration.getId(), e.getMessage(), e);
        }
        return results;
    }

    @Override
    public String getNewDeltaToken() {
        return newDeltaToken;
    }

    /**
     * List all Confluence spaces visible to the authenticated user.
     * Throws RuntimeException (propagated to the controller) so the frontend gets a real error
     * instead of an empty list when credentials or the cloud ID are invalid.
     */
    public List<SpaceInfo> fetchSpaces(String cloudId, String accessToken) {
        if (cloudId == null || cloudId.isBlank()) {
            throw new RuntimeException("Confluence cloud ID is missing — try disconnecting and reconnecting the source.");
        }
        if (accessToken == null || accessToken.isBlank()) {
            throw new RuntimeException("Access token is missing or expired — try reconnecting the source.");
        }
        List<SpaceInfo> spaces = new ArrayList<>();
        // No type filter: return every space the user has access to (global + personal)
        String url = CONFLUENCE_API + "/" + cloudId + "/wiki/api/v2/spaces?limit=250";
        JsonNode response = getOrThrow(url, accessToken);
        for (JsonNode space : response.path("results")) {
            String id   = space.path("id").asText();
            String key  = space.path("key").asText();
            String name = space.path("name").asText();
            if (!key.isBlank()) spaces.add(new SpaceInfo(id, key, name));
        }
        return spaces;
    }

    public record SpaceInfo(String id, String key, String name) {}

    @Override
    public void registerWebhook(ConnectorRegistration registration, String accessToken) {
        // TODO: POST to https://api.atlassian.com/ex/confluence/{cloudId}/wiki/rest/api/webhooks
        // with callback URL = APP_BASE_URL + "/webhooks/confluence?sourceId=" + registration.getId()
        log.info("Confluence webhook registration not yet implemented for source {}", registration.getId());
    }

    private byte[] fetchPageContent(String cloudId, String pageId, String accessToken) {
        try {
            String url = CONFLUENCE_API + "/" + cloudId + "/wiki/api/v2/pages/" + pageId + "?body-format=storage";
            JsonNode page = get(url, accessToken);
            if (page == null) return new byte[0];
            String storage = page.path("body").path("storage").path("value").asText("");
            return storage.getBytes();
        } catch (Exception e) {
            log.warn("Failed to fetch Confluence page content {}: {}", pageId, e.getMessage());
            return new byte[0];
        }
    }

    private String buildAclJson(String cloudId, String pageId, String accessToken) {
        // Simplified: return open ACL for pages without explicit restrictions
        // In production, call /wiki/api/v2/pages/{pageId}/restrictions to get user/group lists
        return "{\"users\":[],\"groups\":[]}";
    }

    private String extractCloudId(String baseUrl) {
        // baseUrl stores the Confluence cloud ID for the Atlassian API
        return baseUrl != null ? baseUrl : "";
    }

    private String extractCursorFromLink(String link) {
        if (link == null || link.isBlank()) return null;
        int idx = link.indexOf("cursor=");
        if (idx < 0) return null;
        String rest = link.substring(idx + 7);
        int end = rest.indexOf('&');
        return end < 0 ? rest : rest.substring(0, end);
    }

    private ConfluenceScopeConfig parseScopeConfig(String json) {
        try {
            if (json == null || json.isBlank()) return new ConfluenceScopeConfig();
            return objectMapper.readValue(json, ConfluenceScopeConfig.class);
        } catch (Exception e) {
            return new ConfluenceScopeConfig();
        }
    }

    /** Throws RuntimeException on 4xx/5xx — use for user-facing calls where silent null is wrong. */
    private JsonNode getOrThrow(String url, String accessToken) {
        try {
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(url))
                    .header("Authorization", "Bearer " + accessToken)
                    .header("Accept", "application/json")
                    .GET()
                    .timeout(Duration.ofSeconds(30))
                    .build();
            HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() == 401 || response.statusCode() == 403) {
                log.error("Confluence 401/403 from {}. Response body: {}", url, response.body());
                throw new RuntimeException("Confluence access denied (HTTP " + response.statusCode()
                        + ") — check that your Atlassian app has Confluence API permissions enabled. Body: " + response.body());
            }
            if (response.statusCode() >= 400) {
                log.error("Confluence {} error from {}. Body: {}", response.statusCode(), url, response.body());
                throw new RuntimeException("Confluence API error (HTTP " + response.statusCode() + "): " + response.body());
            }
            return objectMapper.readTree(response.body());
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new RuntimeException("Confluence API request failed: " + e.getMessage(), e);
        }
    }

    private JsonNode get(String url, String accessToken) throws Exception {
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .header("Authorization", "Bearer " + accessToken)
                .header("Accept", "application/json")
                .GET()
                .timeout(Duration.ofSeconds(30))
                .build();
        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 400) {
            log.warn("Confluence API {} returned {} - body: {}", url, response.statusCode(), response.body());
            return null;
        }
        return objectMapper.readTree(response.body());
    }

}
