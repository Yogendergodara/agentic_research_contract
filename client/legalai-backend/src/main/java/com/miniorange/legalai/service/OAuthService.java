package com.miniorange.legalai.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.entity.ConnectorCredential;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.ConnectorType;
import com.miniorange.legalai.repository.ConnectorCredentialRepository;
import com.miniorange.legalai.repository.ConnectorRegistrationRepository;
import com.miniorange.legalai.repository.TenantRepository;
import com.miniorange.legalai.repository.UserRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

/**
 * Handles OAuth 2.0 authorization code flow for all connector types.
 *
 * Key design: NO database record is written until the OAuth callback succeeds.
 * The state parameter carries all connector metadata (type, name, tenantId, userId, etc.)
 * so the callback can create the registration atomically with the token exchange.
 */
@Service
public class OAuthService {

    private static final Logger log = LoggerFactory.getLogger(OAuthService.class);

    private static final String ATLASSIAN_AUTH_URL  = "https://auth.atlassian.com/authorize";
    private static final String ATLASSIAN_TOKEN_URL = "https://auth.atlassian.com/oauth/token";
    private static final String MICROSOFT_AUTH_URL  = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize";
    private static final String MICROSOFT_TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token";
    private static final String GOOGLE_AUTH_URL     = "https://accounts.google.com/o/oauth2/v2/auth";
    private static final String GOOGLE_TOKEN_URL    = "https://oauth2.googleapis.com/token";

    private final TokenEncryptionService          encryption;
    private final ConnectorRegistrationRepository registrationRepository;
    private final ConnectorCredentialRepository   credentialRepository;
    private final TenantRepository                tenantRepository;
    private final UserRepository                  userRepository;
    private final ObjectMapper                    objectMapper;
    private final HttpClient                      httpClient;
    private final String                          appBaseUrl;

    @Value("${connector.confluence.client-id:}")   private String confluenceClientId;
    @Value("${connector.confluence.client-secret:}") private String confluenceClientSecret;
    @Value("${connector.sharepoint.client-id:}")   private String sharepointClientId;
    @Value("${connector.sharepoint.client-secret:}") private String sharepointClientSecret;
    @Value("${connector.googledrive.client-id:}")  private String googleClientId;
    @Value("${connector.googledrive.client-secret:}") private String googleClientSecret;
    @Value("${connector.onedrive.client-id:}")     private String onedriveClientId;
    @Value("${connector.onedrive.client-secret:}") private String onedriveClientSecret;

    public OAuthService(
            TokenEncryptionService encryption,
            ConnectorRegistrationRepository registrationRepository,
            ConnectorCredentialRepository credentialRepository,
            TenantRepository tenantRepository,
            UserRepository userRepository,
            ObjectMapper objectMapper,
            @Value("${app.base-url:http://localhost:8080/api/v1}") String appBaseUrl) {
        this.encryption             = encryption;
        this.registrationRepository = registrationRepository;
        this.credentialRepository   = credentialRepository;
        this.tenantRepository       = tenantRepository;
        this.userRepository         = userRepository;
        this.objectMapper           = objectMapper;
        this.appBaseUrl             = appBaseUrl;
        this.httpClient = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(30))
                .build();
    }

    /**
     * Build the provider OAuth URL. All connector metadata is encoded in the state —
     * no DB record is created here.
     */
    public String buildAuthorizationUrl(ConnectorType type, String tenantId, String userId,
                                        String name, String baseUrl, Integer maxFileSizeMb) {
        String state = encodeState(Map.of(
                "tenantId",     tenantId != null ? tenantId : "",
                "userId",       userId,
                "type",         type.name(),
                "name",         name != null ? name : type.name(),
                "baseUrl",      baseUrl != null ? baseUrl : "",
                "maxFileSizeMb", maxFileSizeMb != null ? String.valueOf(maxFileSizeMb) : "50"
        ));
        String callbackUrl = appBaseUrl + "/oauth/callback/" + type.name().toLowerCase();

        return switch (type) {
            case CONFLUENCE -> ATLASSIAN_AUTH_URL
                    + "?audience=api.atlassian.com"
                    + "&client_id=" + confluenceClientId
                    + "&scope=" + encode("read:space:confluence read:page:confluence read:content:confluence read:content-details:confluence read:user:confluence offline_access")
                    + "&redirect_uri=" + encode(callbackUrl)
                    + "&state=" + encode(state)
                    + "&response_type=code&prompt=consent";

            case SHAREPOINT, ONEDRIVE -> {
                String clientId = type == ConnectorType.SHAREPOINT ? sharepointClientId : onedriveClientId;
                yield MICROSOFT_AUTH_URL
                        + "?client_id=" + clientId
                        + "&response_type=code"
                        + "&redirect_uri=" + encode(callbackUrl)
                        + "&scope=" + encode("Files.Read.All Sites.Read.All offline_access")
                        + "&state=" + encode(state);
            }

            case GOOGLE_DRIVE -> GOOGLE_AUTH_URL
                    + "?client_id=" + googleClientId
                    + "&response_type=code"
                    + "&redirect_uri=" + encode(callbackUrl)
                    + "&scope=" + encode("https://www.googleapis.com/auth/drive.readonly")
                    + "&access_type=offline&prompt=consent"
                    + "&state=" + encode(state);

            case DMS -> throw new IllegalArgumentException("DMS connector uses API key, not OAuth");
        };
    }

    /**
     * Exchange the authorization code for tokens, create the registration record, and
     * persist the encrypted credential — all in one transaction so nothing is saved if
     * the token exchange fails.
     */
    @Transactional
    public ConnectorRegistration handleCallback(ConnectorType type, String code, Map<String, String> stateData) {
        String callbackUrl = appBaseUrl + "/oauth/callback/" + type.name().toLowerCase();
        Map<String, String> tokenResponse = exchangeCode(type, code, callbackUrl);

        String accessToken  = tokenResponse.get("access_token");
        String refreshToken = tokenResponse.getOrDefault("refresh_token", "");
        long   expiresIn    = Long.parseLong(tokenResponse.getOrDefault("expires_in", "3600"));
        String scopes       = tokenResponse.getOrDefault("scope", "");

        String plainJson;
        try {
            plainJson = objectMapper.writeValueAsString(Map.of(
                    "accessToken",  accessToken,
                    "refreshToken", refreshToken,
                    "expiresAt",    Instant.now().plusSeconds(expiresIn).toString(),
                    "scopes",       scopes
            ));
        } catch (Exception e) {
            throw new RuntimeException("Failed to serialize token payload", e);
        }

        String tenantId = stateData.get("tenantId");
        String userId   = stateData.get("userId");
        String name     = stateData.getOrDefault("name", type.name());
        String baseUrl  = stateData.getOrDefault("baseUrl", "");
        int maxFileSizeMb = Integer.parseInt(stateData.getOrDefault("maxFileSizeMb", "50"));

        // Confluence: discover cloud ID and workspace URL from Atlassian's accessible-resources API.
        String confluenceWorkspaceUrl = null;
        if (type == ConnectorType.CONFLUENCE) {
            AtlassianResource resource = fetchAtlassianResource(accessToken);
            baseUrl = resource.cloudId();
            confluenceWorkspaceUrl = resource.workspaceUrl();
        }

        Tenant tenant = tenantRepository.findById(tenantId)
                .orElseThrow(() -> new RuntimeException("Tenant not found: " + tenantId));
        User owner = userRepository.findById(Long.parseLong(userId))
                .orElseThrow(() -> new RuntimeException("User not found: " + userId));

        ConnectorRegistration reg = new ConnectorRegistration();
        reg.setTenant(tenant);
        reg.setOwner(owner);
        reg.setType(type);
        reg.setName(name);
        reg.setStatus("ACTIVE");
        reg.setBaseUrl(baseUrl.isBlank() ? null : baseUrl);
        reg.setWorkspaceUrl(confluenceWorkspaceUrl);
        reg.setMaxFileSizeMb(maxFileSizeMb);
        // Don't auto-schedule: the user must configure spaces first via the space picker,
        // which explicitly calls triggerSync after saving the config.
        reg.setNextSyncAt(null);
        registrationRepository.save(reg);

        ConnectorCredential credential = new ConnectorCredential();
        credential.setRegistration(reg);
        credential.setEncryptedPayload(encryption.encrypt(plainJson));
        credentialRepository.save(credential);

        return reg;
    }

    /**
     * Return a valid access token, refreshing if needed.
     */
    public String refreshTokenIfNeeded(ConnectorRegistration registration, ConnectorCredential credential) {
        if (credential == null) return "";
        try {
            String plainJson = encryption.decrypt(credential.getEncryptedPayload());
            JsonNode tokens  = objectMapper.readTree(plainJson);

            Instant expiresAt = Instant.parse(tokens.path("expiresAt").asText(Instant.now().toString()));
            if (Instant.now().isBefore(expiresAt.minusSeconds(300))) {
                return tokens.path("accessToken").asText();
            }

            String refreshToken = tokens.path("refreshToken").asText("");
            if (refreshToken.isBlank()) {
                return tokens.path("accessToken").asText();
            }

            Map<String, String> newTokens  = doRefresh(registration.getType(), refreshToken);
            String newAccessToken  = newTokens.get("access_token");
            long   expiresIn       = Long.parseLong(newTokens.getOrDefault("expires_in", "3600"));
            String newRefreshToken = newTokens.getOrDefault("refresh_token", refreshToken);

            String updatedJson = objectMapper.writeValueAsString(Map.of(
                    "accessToken",  newAccessToken,
                    "refreshToken", newRefreshToken,
                    "expiresAt",    Instant.now().plusSeconds(expiresIn).toString(),
                    "scopes",       tokens.path("scopes").asText("")
            ));
            credential.setEncryptedPayload(encryption.encrypt(updatedJson));
            return newAccessToken;
        } catch (Exception e) {
            log.error("Token refresh failed for registration {}: {}", registration.getId(), e.getMessage());
            return "";
        }
    }

    public Map<String, String> decodeState(String state) {
        try {
            String json  = new String(Base64.getUrlDecoder().decode(state), StandardCharsets.UTF_8);
            JsonNode node = objectMapper.readTree(json);
            Map<String, String> result = new HashMap<>();
            node.properties().forEach(e -> result.put(e.getKey(), e.getValue().asText()));
            return result;
        } catch (Exception e) {
            throw new RuntimeException("State decoding failed", e);
        }
    }

    // ── private helpers ────────────────────────────────────────────────────────

    private Map<String, String> exchangeCode(ConnectorType type, String code, String callbackUrl) {
        String tokenUrl = switch (type) {
            case CONFLUENCE   -> ATLASSIAN_TOKEN_URL;
            case SHAREPOINT   -> MICROSOFT_TOKEN_URL;
            case ONEDRIVE     -> MICROSOFT_TOKEN_URL;
            case GOOGLE_DRIVE -> GOOGLE_TOKEN_URL;
            case DMS          -> throw new IllegalArgumentException("DMS not OAuth");
        };
        String body = "grant_type=authorization_code"
                + "&code="          + encode(code)
                + "&redirect_uri="  + encode(callbackUrl)
                + "&client_id="     + encode(getClientId(type))
                + "&client_secret=" + encode(getClientSecret(type));
        return postForm(tokenUrl, body);
    }

    private Map<String, String> doRefresh(ConnectorType type, String refreshToken) {
        String tokenUrl = switch (type) {
            case CONFLUENCE          -> ATLASSIAN_TOKEN_URL;
            case SHAREPOINT, ONEDRIVE -> MICROSOFT_TOKEN_URL;
            case GOOGLE_DRIVE        -> GOOGLE_TOKEN_URL;
            case DMS                 -> throw new IllegalArgumentException("DMS not OAuth");
        };
        String body = "grant_type=refresh_token"
                + "&refresh_token=" + encode(refreshToken)
                + "&client_id="     + encode(getClientId(type))
                + "&client_secret=" + encode(getClientSecret(type));
        return postForm(tokenUrl, body);
    }

    private Map<String, String> postForm(String url, String formBody) {
        try {
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(url))
                    .header("Content-Type", "application/x-www-form-urlencoded")
                    .POST(HttpRequest.BodyPublishers.ofString(formBody, StandardCharsets.UTF_8))
                    .timeout(Duration.ofSeconds(30))
                    .build();
            HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() >= 400) {
                throw new RuntimeException("Token endpoint " + url + " returned " + response.statusCode() + ": " + response.body());
            }
            JsonNode node = objectMapper.readTree(response.body());
            Map<String, String> result = new HashMap<>();
            node.properties().forEach(e -> result.put(e.getKey(), e.getValue().asText()));
            return result;
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new RuntimeException("HTTP request to " + url + " failed", e);
        }
    }

    private String encodeState(Map<String, String> data) {
        try {
            String json = objectMapper.writeValueAsString(data);
            return Base64.getUrlEncoder().encodeToString(json.getBytes(StandardCharsets.UTF_8));
        } catch (Exception e) {
            throw new RuntimeException("State encoding failed", e);
        }
    }

    private String getClientId(ConnectorType type) {
        return switch (type) {
            case CONFLUENCE   -> confluenceClientId;
            case SHAREPOINT   -> sharepointClientId;
            case GOOGLE_DRIVE -> googleClientId;
            case ONEDRIVE     -> onedriveClientId;
            case DMS          -> "";
        };
    }

    private String getClientSecret(ConnectorType type) {
        return switch (type) {
            case CONFLUENCE   -> confluenceClientSecret;
            case SHAREPOINT   -> sharepointClientSecret;
            case GOOGLE_DRIVE -> googleClientSecret;
            case ONEDRIVE     -> onedriveClientSecret;
            case DMS          -> "";
        };
    }

    private String encode(String value) {
        return URLEncoder.encode(value, StandardCharsets.UTF_8);
    }

    private record AtlassianResource(String cloudId, String workspaceUrl) {}

    /** Calls Atlassian's accessible-resources endpoint to discover the cloud ID and workspace URL. */
    private AtlassianResource fetchAtlassianResource(String accessToken) {
        try {
            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create("https://api.atlassian.com/oauth/token/accessible-resources"))
                    .header("Authorization", "Bearer " + accessToken)
                    .header("Accept", "application/json")
                    .GET()
                    .timeout(Duration.ofSeconds(15))
                    .build();
            HttpResponse<String> res = httpClient.send(req, HttpResponse.BodyHandlers.ofString());
            if (res.statusCode() >= 400) {
                log.warn("accessible-resources returned HTTP {}", res.statusCode());
                return new AtlassianResource("", null);
            }
            JsonNode arr = objectMapper.readTree(res.body());
            if (arr.isArray() && arr.size() > 0) {
                JsonNode first = arr.get(0);
                String cloudId      = first.path("id").asText("");
                String workspaceUrl = first.path("url").asText(null);
                return new AtlassianResource(cloudId, workspaceUrl);
            }
        } catch (Exception e) {
            log.warn("Failed to discover Atlassian resource: {}", e.getMessage());
        }
        return new AtlassianResource("", null);
    }
}
