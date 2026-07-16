package com.miniorange.legalai.service.connector;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.service.connector.scope.SharePointScopeConfig;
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
import java.util.List;

/**
 * SharePoint connector using Microsoft Graph API delta queries.
 * Incremental sync via /sites/{siteId}/drive/root/delta?token={deltaLink}.
 * ACL from Graph /driveItem/{itemId}/permissions.
 */
@Component
public class SharePointConnector implements DocumentConnector {

    private static final Logger log = LoggerFactory.getLogger(SharePointConnector.class);
    private static final String GRAPH_BASE = "https://graph.microsoft.com/v1.0";

    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private String newDeltaToken;

    public SharePointConnector(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
        this.httpClient = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(30)).build();
    }

    @Override
    public List<ConnectorDocument> fetchChanges(ConnectorRegistration registration,
                                                 String accessToken,
                                                 String deltaToken) {
        List<ConnectorDocument> results = new ArrayList<>();
        try {
            SharePointScopeConfig scope = parseScopeConfig(registration.getScopeConfigJson());

            // Determine which sites to sync
            List<String> siteIds = scope.getSiteIds().isEmpty()
                    ? fetchAllSiteIds(accessToken)
                    : scope.getSiteIds();

            for (String siteId : siteIds) {
                String deltaUrl = deltaToken != null
                        ? deltaToken  // deltaLink from previous sync already contains full URL
                        : GRAPH_BASE + "/sites/" + siteId + "/drive/root/delta";

                processDelta(siteId, deltaUrl, accessToken, scope, results);
            }
        } catch (Exception e) {
            log.error("SharePoint sync error for registration {}: {}", registration.getId(), e.getMessage());
        }
        return results;
    }

    private void processDelta(String siteId, String url, String accessToken,
                               SharePointScopeConfig scope, List<ConnectorDocument> results) throws Exception {
        String nextUrl = url;
        String deltaLink = null;

        while (nextUrl != null) {
            JsonNode response = get(nextUrl, accessToken);
            if (response == null) break;

            for (JsonNode item : response.path("value")) {
                boolean deleted = item.has("deleted");

                // Scope filter: folder path
                String itemPath = item.path("parentReference").path("path").asText("");
                if (!scope.getFolderPaths().isEmpty()) {
                    boolean inScope = scope.getFolderPaths().stream()
                            .anyMatch(p -> itemPath.contains(p));
                    if (!inScope && !deleted) continue;
                }

                String itemId = item.path("id").asText();
                String name = item.path("name").asText();
                String webUrl = item.path("webUrl").asText("");
                String etag = item.path("eTag").asText("");
                String lastModStr = item.path("lastModifiedDateTime").asText("");
                Instant lastMod = lastModStr.isBlank() ? Instant.now() : Instant.parse(lastModStr);
                long size = item.path("size").asLong(0);
                String mimeType = item.path("file").path("mimeType").asText("application/octet-stream");

                if (deleted) {
                    results.add(ConnectorDocument.builder()
                            .externalId("sharepoint:" + itemId)
                            .deleted(true)
                            .build());
                    continue;
                }

                // Only index files, not folders
                if (!item.has("file")) continue;

                byte[] content = downloadContent(siteId, itemId, accessToken);
                String aclJson = buildAclJson(siteId, itemId, accessToken);

                results.add(ConnectorDocument.builder()
                        .externalId("sharepoint:" + itemId)
                        .externalEtag(etag)
                        .url(webUrl)
                        .title(name)
                        .contentType(mimeType)
                        .sizeBytes(size)
                        .lastModified(lastMod)
                        .aclJson(aclJson)
                        .content(content)
                        .deleted(false)
                        .build());
            }

            if (response.has("@odata.nextLink")) {
                nextUrl = response.path("@odata.nextLink").asText();
            } else {
                deltaLink = response.path("@odata.deltaLink").asText(null);
                nextUrl = null;
            }
        }

        if (deltaLink != null) {
            this.newDeltaToken = deltaLink;
        }
    }

    @Override
    public String getNewDeltaToken() {
        return newDeltaToken;
    }

    @Override
    public void registerWebhook(ConnectorRegistration registration, String accessToken) {
        // TODO: POST /subscriptions with Graph change notifications
        log.info("SharePoint webhook registration not yet implemented for source {}", registration.getId());
    }

    private List<String> fetchAllSiteIds(String accessToken) {
        // Returns a default root site for simplicity; in production enumerate all sites
        return List.of("root");
    }

    private byte[] downloadContent(String siteId, String itemId, String accessToken) {
        try {
            String url = GRAPH_BASE + "/sites/" + siteId + "/drive/items/" + itemId + "/content";
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(url))
                    .header("Authorization", "Bearer " + accessToken)
                    .GET()
                    .timeout(Duration.ofSeconds(60))
                    .build();
            HttpResponse<byte[]> response = httpClient.send(request, HttpResponse.BodyHandlers.ofByteArray());
            return response.statusCode() < 400 ? response.body() : new byte[0];
        } catch (Exception e) {
            log.warn("Failed to download SharePoint item {}: {}", itemId, e.getMessage());
            return new byte[0];
        }
    }

    private String buildAclJson(String siteId, String itemId, String accessToken) {
        // TODO: GET /sites/{siteId}/drive/items/{itemId}/permissions → parse grantedToV2
        return "{\"users\":[],\"groups\":[]}";
    }

    private SharePointScopeConfig parseScopeConfig(String json) {
        try {
            if (json == null || json.isBlank()) return new SharePointScopeConfig();
            return objectMapper.readValue(json, SharePointScopeConfig.class);
        } catch (Exception e) {
            return new SharePointScopeConfig();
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
            log.warn("Graph API {} returned {}", url, response.statusCode());
            return null;
        }
        return objectMapper.readTree(response.body());
    }
}
