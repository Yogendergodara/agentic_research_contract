package com.miniorange.legalai.service.connector;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.service.connector.scope.DmsScopeConfig;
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
import java.util.Base64;
import java.util.List;

/**
 * Generic DMS connector supporting REST and CMIS-based document management systems.
 * Uses polling instead of webhooks. The base URL and credentials are stored in ConnectorRegistration.
 * Delta token is a timestamp-based cursor (ISO-8601) of the last successful sync.
 */
@Component
public class DmsConnector implements DocumentConnector {

    private static final Logger log = LoggerFactory.getLogger(DmsConnector.class);

    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private String newDeltaToken;

    public DmsConnector(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
        this.httpClient = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(30)).build();
    }

    @Override
    public List<ConnectorDocument> fetchChanges(ConnectorRegistration registration,
                                                 String accessToken,
                                                 String deltaToken) {
        List<ConnectorDocument> results = new ArrayList<>();
        try {
            DmsScopeConfig scope = parseScopeConfig(registration.getScopeConfigJson());
            String baseUrl = registration.getBaseUrl();
            if (baseUrl == null || baseUrl.isBlank()) {
                log.warn("DMS registration {} has no baseUrl configured", registration.getId());
                return results;
            }

            // Build query URL — use modifiedSince for incremental sync
            String sinceParam = deltaToken != null ? "&modifiedSince=" + deltaToken : "";
            String rootPath = scope.getRootPath() != null ? scope.getRootPath() : "/";
            String url = baseUrl + "/api/documents?path=" + rootPath + sinceParam + "&limit=100";

            JsonNode response = get(url, accessToken);
            if (response == null) return results;

            for (JsonNode doc : response.path("documents")) {
                String docId = doc.path("id").asText();
                String title = doc.path("title").asText(docId);
                String docUrl = doc.path("url").asText("");
                String mimeType = doc.path("mimeType").asText("application/pdf");
                long size = doc.path("size").asLong(0);
                String modStr = doc.path("modifiedAt").asText("");
                Instant lastMod = modStr.isBlank() ? Instant.now() : Instant.parse(modStr);
                boolean deleted = doc.path("deleted").asBoolean(false);

                if (deleted) {
                    results.add(ConnectorDocument.builder()
                            .externalId("dms:" + docId)
                            .deleted(true)
                            .build());
                    continue;
                }

                // Check folder depth scope
                int depth = docUrl.split("/").length;
                if (scope.getMaxDepth() > 0 && depth > scope.getMaxDepth()) continue;

                byte[] content = downloadDocument(baseUrl, docId, accessToken);

                results.add(ConnectorDocument.builder()
                        .externalId("dms:" + docId)
                        .externalEtag(modStr)
                        .url(docUrl)
                        .title(title)
                        .contentType(mimeType)
                        .sizeBytes(size)
                        .lastModified(lastMod)
                        .aclJson("{\"users\":[],\"groups\":[]}")
                        .content(content)
                        .deleted(false)
                        .build());
            }

            this.newDeltaToken = Instant.now().toString();

        } catch (Exception e) {
            log.error("DMS sync error for registration {}: {}", registration.getId(), e.getMessage());
        }
        return results;
    }

    @Override
    public String getNewDeltaToken() {
        return newDeltaToken;
    }

    @Override
    public void registerWebhook(ConnectorRegistration registration, String accessToken) {
        // DMS uses polling only — no webhook support
        log.debug("DMS connector uses polling; no webhook registered for source {}", registration.getId());
    }

    private byte[] downloadDocument(String baseUrl, String docId, String accessToken) {
        try {
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(baseUrl + "/api/documents/" + docId + "/content"))
                    .header("Authorization", "Bearer " + accessToken)
                    .GET()
                    .timeout(Duration.ofSeconds(60))
                    .build();
            HttpResponse<byte[]> response = httpClient.send(request, HttpResponse.BodyHandlers.ofByteArray());
            return response.statusCode() < 400 ? response.body() : new byte[0];
        } catch (Exception e) {
            log.warn("Failed to download DMS document {}: {}", docId, e.getMessage());
            return new byte[0];
        }
    }

    private DmsScopeConfig parseScopeConfig(String json) {
        try {
            if (json == null || json.isBlank()) return new DmsScopeConfig();
            return objectMapper.readValue(json, DmsScopeConfig.class);
        } catch (Exception e) {
            return new DmsScopeConfig();
        }
    }

    private JsonNode get(String url, String accessToken) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .GET()
                .timeout(Duration.ofSeconds(30));
        if (accessToken != null && !accessToken.isBlank()) {
            builder.header("Authorization", "Bearer " + accessToken);
        }
        HttpResponse<String> response = httpClient.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 400) {
            log.warn("DMS API {} returned {}", url, response.statusCode());
            return null;
        }
        return objectMapper.readTree(response.body());
    }
}
