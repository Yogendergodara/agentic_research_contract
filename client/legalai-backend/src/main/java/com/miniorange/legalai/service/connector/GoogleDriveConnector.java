package com.miniorange.legalai.service.connector;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.service.connector.scope.GoogleDriveScopeConfig;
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
 * Google Drive connector using the Drive Changes API.
 * Incremental sync via GET /drive/v3/changes?pageToken={token}.
 * Exports Google Docs/Sheets as DOCX/XLSX for extraction.
 */
@Component
public class GoogleDriveConnector implements DocumentConnector {

    private static final Logger log = LoggerFactory.getLogger(GoogleDriveConnector.class);
    private static final String DRIVE_API = "https://www.googleapis.com/drive/v3";

    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private String newDeltaToken;

    public GoogleDriveConnector(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
        this.httpClient = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(30)).build();
    }

    @Override
    public List<ConnectorDocument> fetchChanges(ConnectorRegistration registration,
                                                 String accessToken,
                                                 String deltaToken) {
        List<ConnectorDocument> results = new ArrayList<>();
        try {
            GoogleDriveScopeConfig scope = parseScopeConfig(registration.getScopeConfigJson());

            // Get initial page token if none stored
            String pageToken = deltaToken != null ? deltaToken : fetchStartPageToken(accessToken);

            String nextPageToken = pageToken;
            String newStartPageToken = null;

            while (nextPageToken != null) {
                String url = DRIVE_API + "/changes?pageToken=" + nextPageToken
                        + "&includeRemoved=true&supportsAllDrives=true"
                        + (scope.isIncludeSharedDrives() ? "&includeItemsFromAllDrives=true" : "")
                        + "&fields=nextPageToken,newStartPageToken,changes(fileId,removed,file(id,name,mimeType,size,modifiedTime,webViewLink,md5Checksum,parents,permissions))";

                JsonNode response = get(url, accessToken);
                if (response == null) break;

                for (JsonNode change : response.path("changes")) {
                    boolean removed = change.path("removed").asBoolean(false);
                    String fileId = change.path("fileId").asText();

                    if (removed) {
                        results.add(ConnectorDocument.builder()
                                .externalId("gdrive:" + fileId)
                                .deleted(true)
                                .build());
                        continue;
                    }

                    JsonNode file = change.path("file");
                    if (file.isMissingNode()) continue;

                    // Scope filter: parent folder
                    if (!scope.getFolderIds().isEmpty()) {
                        boolean inScope = false;
                        for (JsonNode parent : file.path("parents")) {
                            if (scope.getFolderIds().contains(parent.asText())) {
                                inScope = true;
                                break;
                            }
                        }
                        if (!inScope) continue;
                    }

                    String mimeType = file.path("mimeType").asText("");
                    // Skip Google Apps Script, Forms, etc.
                    if (mimeType.contains("google-apps.script") || mimeType.contains("google-apps.form")) continue;

                    String name = file.path("name").asText();
                    String webUrl = file.path("webViewLink").asText("");
                    String etag = file.path("md5Checksum").asText(Instant.now().toString());
                    String modStr = file.path("modifiedTime").asText("");
                    Instant lastMod = modStr.isBlank() ? Instant.now() : Instant.parse(modStr);
                    long size = file.path("size").asLong(0);

                    byte[] content = downloadFile(fileId, mimeType, accessToken);
                    String exportMime = resolveExportMimeType(mimeType);
                    String aclJson = buildAclJson(file.path("permissions"));

                    results.add(ConnectorDocument.builder()
                            .externalId("gdrive:" + fileId)
                            .externalEtag(etag)
                            .url(webUrl)
                            .title(name)
                            .contentType(exportMime)
                            .sizeBytes(size > 0 ? size : content.length)
                            .lastModified(lastMod)
                            .aclJson(aclJson)
                            .content(content)
                            .deleted(false)
                            .build());
                }

                nextPageToken = response.has("nextPageToken")
                        ? response.path("nextPageToken").asText()
                        : null;
                if (response.has("newStartPageToken")) {
                    newStartPageToken = response.path("newStartPageToken").asText();
                }
            }

            this.newDeltaToken = newStartPageToken != null ? newStartPageToken : pageToken;

        } catch (Exception e) {
            log.error("Google Drive sync error for registration {}: {}", registration.getId(), e.getMessage());
        }
        return results;
    }

    @Override
    public String getNewDeltaToken() {
        return newDeltaToken;
    }

    @Override
    public void registerWebhook(ConnectorRegistration registration, String accessToken) {
        // TODO: POST /drive/v3/changes/watch with channelId and expiration
        log.info("Google Drive webhook registration not yet implemented for source {}", registration.getId());
    }

    private String fetchStartPageToken(String accessToken) {
        try {
            JsonNode response = get(DRIVE_API + "/changes/startPageToken?supportsAllDrives=true", accessToken);
            return response != null ? response.path("startPageToken").asText() : "1";
        } catch (Exception e) {
            return "1";
        }
    }

    private byte[] downloadFile(String fileId, String mimeType, String accessToken) {
        try {
            String url;
            if (mimeType.startsWith("application/vnd.google-apps.")) {
                // Export Google Docs native formats
                String exportMime = resolveExportMimeForDownload(mimeType);
                url = DRIVE_API + "/files/" + fileId + "/export?mimeType=" + exportMime;
            } else {
                url = DRIVE_API + "/files/" + fileId + "?alt=media";
            }
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(url))
                    .header("Authorization", "Bearer " + accessToken)
                    .GET()
                    .timeout(Duration.ofSeconds(60))
                    .build();
            HttpResponse<byte[]> response = httpClient.send(request, HttpResponse.BodyHandlers.ofByteArray());
            return response.statusCode() < 400 ? response.body() : new byte[0];
        } catch (Exception e) {
            log.warn("Failed to download Drive file {}: {}", fileId, e.getMessage());
            return new byte[0];
        }
    }

    private String resolveExportMimeType(String googleMime) {
        return switch (googleMime) {
            case "application/vnd.google-apps.document" ->
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
            case "application/vnd.google-apps.spreadsheet" ->
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
            case "application/vnd.google-apps.presentation" ->
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation";
            default -> googleMime;
        };
    }

    private String resolveExportMimeForDownload(String googleMime) {
        return switch (googleMime) {
            case "application/vnd.google-apps.document" ->
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
            case "application/vnd.google-apps.spreadsheet" ->
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
            case "application/vnd.google-apps.presentation" ->
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation";
            default -> "application/pdf";
        };
    }

    private String buildAclJson(JsonNode permissions) {
        List<String> users = new ArrayList<>();
        List<String> groups = new ArrayList<>();
        for (JsonNode perm : permissions) {
            String type = perm.path("type").asText();
            String email = perm.path("emailAddress").asText("");
            if ("user".equals(type) && !email.isBlank()) users.add(email);
            if ("group".equals(type) && !email.isBlank()) groups.add(email);
        }
        return "{\"users\":" + toJsonArray(users) + ",\"groups\":" + toJsonArray(groups) + "}";
    }

    private String toJsonArray(List<String> items) {
        if (items.isEmpty()) return "[]";
        return "[\"" + String.join("\",\"", items) + "\"]";
    }

    private GoogleDriveScopeConfig parseScopeConfig(String json) {
        try {
            if (json == null || json.isBlank()) return new GoogleDriveScopeConfig();
            return objectMapper.readValue(json, GoogleDriveScopeConfig.class);
        } catch (Exception e) {
            return new GoogleDriveScopeConfig();
        }
    }

    private JsonNode get(String url, String accessToken) throws Exception {
        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(url))
                .header("Authorization", "Bearer " + accessToken)
                .GET()
                .timeout(Duration.ofSeconds(30))
                .build();
        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 400) {
            log.warn("Drive API {} returned {}", url, response.statusCode());
            return null;
        }
        return objectMapper.readTree(response.body());
    }
}
