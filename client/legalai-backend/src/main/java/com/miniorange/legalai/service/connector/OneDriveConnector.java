package com.miniorange.legalai.service.connector;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.service.connector.scope.OneDriveScopeConfig;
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
 * OneDrive connector using Microsoft Graph delta API.
 * Same pattern as SharePoint but scoped to the user's personal OneDrive.
 */
@Component
public class OneDriveConnector implements DocumentConnector {

    private static final Logger log = LoggerFactory.getLogger(OneDriveConnector.class);
    private static final String GRAPH_BASE = "https://graph.microsoft.com/v1.0";

    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private String newDeltaToken;

    public OneDriveConnector(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
        this.httpClient = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(30)).build();
    }

    @Override
    public List<ConnectorDocument> fetchChanges(ConnectorRegistration registration,
                                                 String accessToken,
                                                 String deltaToken) {
        List<ConnectorDocument> results = new ArrayList<>();
        try {
            OneDriveScopeConfig scope = parseScopeConfig(registration.getScopeConfigJson());

            String deltaUrl = deltaToken != null
                    ? deltaToken
                    : GRAPH_BASE + "/me/drive/root/delta";

            String nextUrl = deltaUrl;
            String newDeltaLink = null;

            while (nextUrl != null) {
                JsonNode response = get(nextUrl, accessToken);
                if (response == null) break;

                for (JsonNode item : response.path("value")) {
                    boolean deleted = item.has("deleted");
                    String itemId = item.path("id").asText();

                    if (deleted) {
                        results.add(ConnectorDocument.builder()
                                .externalId("onedrive:" + itemId)
                                .deleted(true)
                                .build());
                        continue;
                    }

                    // Only index files, not folders
                    if (!item.has("file")) continue;

                    // Scope filter: folder path
                    String parentPath = item.path("parentReference").path("path").asText("");
                    if (!scope.getFolderPaths().isEmpty()) {
                        boolean inScope = scope.getFolderPaths().stream()
                                .anyMatch(p -> parentPath.contains(p));
                        if (!inScope) continue;
                    }

                    String name = item.path("name").asText();
                    String webUrl = item.path("webUrl").asText("");
                    String etag = item.path("eTag").asText("");
                    String modStr = item.path("lastModifiedDateTime").asText("");
                    Instant lastMod = modStr.isBlank() ? Instant.now() : Instant.parse(modStr);
                    long size = item.path("size").asLong(0);
                    String mimeType = item.path("file").path("mimeType").asText("application/octet-stream");

                    byte[] content = downloadItem(itemId, accessToken);

                    results.add(ConnectorDocument.builder()
                            .externalId("onedrive:" + itemId)
                            .externalEtag(etag)
                            .url(webUrl)
                            .title(name)
                            .contentType(mimeType)
                            .sizeBytes(size)
                            .lastModified(lastMod)
                            .aclJson("{\"users\":[],\"groups\":[]}")
                            .content(content)
                            .deleted(false)
                            .build());
                }

                if (response.has("@odata.nextLink")) {
                    nextUrl = response.path("@odata.nextLink").asText();
                } else {
                    newDeltaLink = response.path("@odata.deltaLink").asText(null);
                    nextUrl = null;
                }
            }

            this.newDeltaToken = newDeltaLink != null ? newDeltaLink : deltaUrl;

        } catch (Exception e) {
            log.error("OneDrive sync error for registration {}: {}", registration.getId(), e.getMessage());
        }
        return results;
    }

    @Override
    public String getNewDeltaToken() {
        return newDeltaToken;
    }

    @Override
    public void registerWebhook(ConnectorRegistration registration, String accessToken) {
        log.info("OneDrive webhook registration not yet implemented for source {}", registration.getId());
    }

    private byte[] downloadItem(String itemId, String accessToken) {
        try {
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(GRAPH_BASE + "/me/drive/items/" + itemId + "/content"))
                    .header("Authorization", "Bearer " + accessToken)
                    .GET()
                    .timeout(Duration.ofSeconds(60))
                    .build();
            HttpResponse<byte[]> response = httpClient.send(request, HttpResponse.BodyHandlers.ofByteArray());
            return response.statusCode() < 400 ? response.body() : new byte[0];
        } catch (Exception e) {
            log.warn("Failed to download OneDrive item {}: {}", itemId, e.getMessage());
            return new byte[0];
        }
    }

    private OneDriveScopeConfig parseScopeConfig(String json) {
        try {
            if (json == null || json.isBlank()) return new OneDriveScopeConfig();
            return objectMapper.readValue(json, OneDriveScopeConfig.class);
        } catch (Exception e) {
            return new OneDriveScopeConfig();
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
            log.warn("Graph API (OneDrive) {} returned {}", url, response.statusCode());
            return null;
        }
        return objectMapper.readTree(response.body());
    }
}
