package com.miniorange.legalai.controller;

import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.enums.ConnectorType;
import com.miniorange.legalai.service.OAuthService;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.*;

import java.io.IOException;
import java.util.Map;

/**
 * Receives OAuth redirect callbacks from all connector providers.
 * Flow: Provider → GET /oauth/callback/{connector}?code=&state= → create registration + store tokens → redirect to frontend.
 */
@RestController
@RequestMapping("/oauth/callback")
public class OAuthCallbackController {

    private static final Logger log = LoggerFactory.getLogger(OAuthCallbackController.class);

    private final OAuthService oauthService;
    private final String frontendUrl;

    public OAuthCallbackController(OAuthService oauthService,
                                    @Value("${app.frontend-url:http://localhost:5173}") String frontendUrl) {
        this.oauthService = oauthService;
        this.frontendUrl  = frontendUrl;
    }

    @GetMapping("/{connector}")
    public void handleCallback(
            @PathVariable String connector,
            @RequestParam(required = false) String code,
            @RequestParam(required = false) String state,
            @RequestParam(required = false) String error,
            HttpServletResponse response) throws IOException {

        if (error != null || code == null || state == null) {
            log.warn("OAuth callback error for {}: {}", connector, error);
            response.sendRedirect(frontendUrl + "/knowledge?error=" + (error != null ? error : "cancelled"));
            return;
        }

        try {
            ConnectorType type = ConnectorType.valueOf(connector.toUpperCase());
            Map<String, String> stateData = oauthService.decodeState(state);

            ConnectorRegistration reg = oauthService.handleCallback(type, code, stateData);

            log.info("OAuth completed for {} - created registration {}", type, reg.getId());
            response.sendRedirect(frontendUrl + "/knowledge?connected=true&sourceId=" + reg.getId());

        } catch (Exception e) {
            log.error("OAuth callback processing failed for {}: {}", connector, e.getMessage(), e);
            response.sendRedirect(frontendUrl + "/knowledge?error=oauth_failed");
        }
    }
}
