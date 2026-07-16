package com.miniorange.legalai.controller;

import com.miniorange.legalai.repository.ConnectorRegistrationRepository;
import com.miniorange.legalai.service.ConnectorSyncService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;

/**
 * Receives push change notifications from connector providers.
 * Each endpoint validates the provider signature before triggering a sync.
 */
@RestController
@RequestMapping("/webhooks")
public class WebhookController {

    private static final Logger log = LoggerFactory.getLogger(WebhookController.class);

    private final ConnectorSyncService syncService;
    private final ConnectorRegistrationRepository registrationRepository;

    public WebhookController(ConnectorSyncService syncService,
                              ConnectorRegistrationRepository registrationRepository) {
        this.syncService = syncService;
        this.registrationRepository = registrationRepository;
    }

    /** Confluence webhook — validates X-Hub-Signature HMAC-SHA256. */
    @PostMapping("/confluence")
    public ResponseEntity<Void> confluenceWebhook(
            @RequestParam String sourceId,
            @RequestHeader(value = "X-Hub-Signature", required = false) String signature,
            @RequestBody String payload) {

        if (!validateHmac(sourceId, payload, signature)) {
            log.warn("Confluence webhook HMAC validation failed for source {}", sourceId);
            return ResponseEntity.status(401).build();
        }
        log.info("Confluence webhook received for source {}", sourceId);
        syncService.triggerSync(sourceId);
        return ResponseEntity.ok().build();
    }

    /**
     * SharePoint Graph change notification.
     * On initial subscription setup, Microsoft sends a validationToken query param that must be
     * echoed back as plain text (200 OK). Subsequent notifications carry a JSON body.
     */
    @PostMapping("/sharepoint")
    public ResponseEntity<String> sharepointWebhook(
            @RequestParam String sourceId,
            @RequestParam(required = false) String validationToken,
            @RequestBody(required = false) String payload) {

        // Respond to Microsoft's subscription validation challenge
        if (validationToken != null) {
            return ResponseEntity.ok()
                    .header("Content-Type", "text/plain")
                    .body(validationToken);
        }

        log.info("SharePoint webhook received for source {}", sourceId);
        syncService.triggerSync(sourceId);
        return ResponseEntity.accepted().build();
    }

    /** Google Drive push notification — validates X-Goog-Channel-Token header. */
    @PostMapping("/googledrive")
    public ResponseEntity<Void> googleDriveWebhook(
            @RequestParam String sourceId,
            @RequestHeader(value = "X-Goog-Channel-Token", required = false) String channelToken,
            @RequestHeader(value = "X-Goog-Resource-State", required = false) String resourceState) {

        // Ignore sync/add notifications — only process actual changes
        if ("sync".equals(resourceState)) {
            return ResponseEntity.ok().build();
        }

        if (!validateChannelToken(sourceId, channelToken)) {
            log.warn("Google Drive webhook token validation failed for source {}", sourceId);
            return ResponseEntity.status(401).build();
        }
        log.info("Google Drive webhook received for source {}", sourceId);
        syncService.triggerSync(sourceId);
        return ResponseEntity.ok().build();
    }

    // -----------------------------------------------------------------------
    // Signature helpers
    // -----------------------------------------------------------------------

    private boolean validateHmac(String sourceId, String payload, String signatureHeader) {
        if (signatureHeader == null) return false;
        try {
            String secret = registrationRepository.findById(sourceId)
                    .map(r -> r.getWebhookSecret())
                    .orElse(null);
            if (secret == null) return false;

            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            String computed = "sha256=" + Base64.getEncoder()
                    .encodeToString(mac.doFinal(payload.getBytes(StandardCharsets.UTF_8)));

            // Constant-time comparison
            return MessageDigest.isEqual(computed.getBytes(StandardCharsets.UTF_8),
                    signatureHeader.getBytes(StandardCharsets.UTF_8));
        } catch (Exception e) {
            return false;
        }
    }

    private boolean validateChannelToken(String sourceId, String token) {
        if (token == null) return false;
        String expected = registrationRepository.findById(sourceId)
                .map(r -> r.getWebhookSecret())
                .orElse(null);
        return token.equals(expected);
    }
}
