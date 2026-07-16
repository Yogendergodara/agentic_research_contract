package com.miniorange.legalai.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.dto.*;
import com.miniorange.legalai.entity.ConnectorCredential;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.SyncJob;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.ConnectorType;
import com.miniorange.legalai.entity.enums.IndexPriority;
import com.miniorange.legalai.entity.enums.IndexStatus;
import com.miniorange.legalai.repository.ConnectorCredentialRepository;
import com.miniorange.legalai.repository.SyncJobRepository;
import com.miniorange.legalai.repository.SyncedDocumentRepository;
import com.miniorange.legalai.service.ConnectorRegistrationService;
import com.miniorange.legalai.service.ConnectorSyncService;
import com.miniorange.legalai.service.OAuthService;
import com.miniorange.legalai.service.connector.ConfluenceConnector;
import lombok.Builder;
import lombok.Data;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;

import java.time.Instant;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/knowledge")
public class KnowledgeController {

    private static final Logger log = LoggerFactory.getLogger(KnowledgeController.class);

    private final ConnectorRegistrationService registrationService;
    private final ConnectorSyncService syncService;
    private final SyncJobRepository syncJobRepository;
    private final SyncedDocumentRepository documentRepository;
    private final ConnectorCredentialRepository credentialRepository;
    private final OAuthService oauthService;
    private final ConfluenceConnector confluenceConnector;
    private final ObjectMapper objectMapper;

    public KnowledgeController(ConnectorRegistrationService registrationService,
                                ConnectorSyncService syncService,
                                SyncJobRepository syncJobRepository,
                                SyncedDocumentRepository documentRepository,
                                ConnectorCredentialRepository credentialRepository,
                                OAuthService oauthService,
                                ConfluenceConnector confluenceConnector,
                                ObjectMapper objectMapper) {
        this.registrationService  = registrationService;
        this.syncService          = syncService;
        this.syncJobRepository    = syncJobRepository;
        this.documentRepository   = documentRepository;
        this.credentialRepository = credentialRepository;
        this.oauthService         = oauthService;
        this.confluenceConnector  = confluenceConnector;
        this.objectMapper         = objectMapper;
    }

    /** List all connected sources for the authenticated user's tenant. */
    @GetMapping("/sources")
    public ResponseEntity<List<ConnectorSourceResponse>> listSources(Authentication auth) {
        return ResponseEntity.ok(registrationService.listSources(user(auth)));
    }

    /** Initiate a new connector connection (returns OAuth URL or registers DMS). */
    @PostMapping("/sources/connect")
    public ResponseEntity<InitiateConnectResponse> initiateConnect(
            @RequestBody InitiateConnectRequest request,
            Authentication auth) {
        return ResponseEntity.ok(registrationService.initiateConnect(request, user(auth)));
    }

    /** Get status + document counts for a single source. */
    @GetMapping("/sources/{id}/status")
    public ResponseEntity<ConnectorSourceResponse> getSourceStatus(
            @PathVariable String id,
            Authentication auth) {
        User user = user(auth);
        registrationService.findOwnedOrThrow(id, user);
        return ResponseEntity.ok(registrationService.listSources(user).stream()
                .filter(s -> s.getId().equals(id))
                .findFirst()
                .orElseThrow());
    }

    /** List available spaces for a Confluence source (used by the space picker UI). */
    @GetMapping("/sources/{id}/spaces")
    public ResponseEntity<?> listSpaces(
            @PathVariable String id,
            Authentication auth) {
        ConnectorRegistration reg = registrationService.findOwnedOrThrow(id, user(auth));
        if (reg.getType() != ConnectorType.CONFLUENCE) {
            return ResponseEntity.ok(List.of());
        }
        ConnectorCredential cred = credentialRepository.findByRegistration(reg).orElse(null);
        String accessToken = oauthService.refreshTokenIfNeeded(reg, cred);
        try {
            return ResponseEntity.ok(confluenceConnector.fetchSpaces(reg.getBaseUrl(), accessToken));
        } catch (RuntimeException e) {
            return ResponseEntity.status(502).body(Map.of("message", e.getMessage()));
        }
    }

    /** Update the scope configuration (e.g. selected space keys) for a source. */
    @PatchMapping("/sources/{id}/config")
    public ResponseEntity<Void> updateConfig(
            @PathVariable String id,
            @RequestBody Map<String, Object> body,
            Authentication auth) {
        try {
            String scopeConfigJson = objectMapper.writeValueAsString(body);
            registrationService.updateScopeConfig(id, user(auth), scopeConfigJson);
        } catch (Exception e) {
            return ResponseEntity.badRequest().build();
        }
        return ResponseEntity.noContent().build();
    }

    /** Update the sync schedule (frequency) for a source. */
    @PatchMapping("/sources/{id}/schedule")
    public ResponseEntity<Void> updateSchedule(
            @PathVariable String id,
            @RequestBody Map<String, Object> body,
            Authentication auth) {
        Object raw = body.get("syncIntervalMinutes");
        if (raw == null) return ResponseEntity.badRequest().build();
        try {
            int minutes = Integer.parseInt(raw.toString());
            registrationService.updateSyncSchedule(id, user(auth), minutes);
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().build();
        }
        return ResponseEntity.noContent().build();
    }

    /** Reconnect a disconnected source using existing credentials. */
    @PostMapping("/sources/{id}/reconnect")
    public ResponseEntity<Void> reconnect(@PathVariable String id, Authentication auth) {
        registrationService.reconnect(id, user(auth));
        return ResponseEntity.noContent().build();
    }

    /** Soft-disconnect: stop syncing but keep history. */
    @PostMapping("/sources/{id}/disconnect")
    public ResponseEntity<Void> disconnect(@PathVariable String id, Authentication auth) {
        registrationService.disconnect(id, user(auth));
        return ResponseEntity.noContent().build();
    }

    /** Hard-delete: permanently remove the source and all its data. */
    @DeleteMapping("/sources/{id}")
    public ResponseEntity<Void> deleteSource(@PathVariable String id, Authentication auth) {
        registrationService.deleteSource(id, user(auth));
        return ResponseEntity.noContent().build();
    }

    /** Trigger a manual sync for a source. Returns the job ID. */
    @PostMapping("/sources/{id}/sync")
    public ResponseEntity<Map<String, String>> triggerSync(
            @PathVariable String id,
            Authentication auth) {
        log.info("Manual sync requested for source {}", id);
        registrationService.findOwnedOrThrow(id, user(auth));
        String jobId = syncService.triggerSync(id);
        if (jobId == null) {
            log.info("Sync already in progress for source {} - skipping", id);
            return ResponseEntity.ok(Map.of("status", "already_running"));
        }
        log.info("Sync job {} created for source {}", jobId, id);
        return ResponseEntity.ok(Map.of("jobId", jobId));
    }

    /** List sync jobs for a source, newest first. */
    @GetMapping("/sources/{id}/jobs")
    public ResponseEntity<List<SyncJobResponse>> listJobs(
            @PathVariable String id,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size,
            Authentication auth) {
        ConnectorRegistration reg = registrationService.findOwnedOrThrow(id, user(auth));
        Page<SyncJob> jobs = syncJobRepository.findAllByRegistrationOrderByCreatedAtDesc(
                reg, PageRequest.of(page, size));
        return ResponseEntity.ok(jobs.getContent().stream().map(this::toJobResponse).toList());
    }

    /** List synced documents for a source with optional status/priority filters. */
    @GetMapping("/sources/{id}/documents")
    public ResponseEntity<List<SyncedDocumentResponse>> listDocuments(
            @PathVariable String id,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "50") int size,
            @RequestParam(required = false) IndexStatus status,
            @RequestParam(required = false) IndexPriority priority,
            Authentication auth) {
        ConnectorRegistration reg = registrationService.findOwnedOrThrow(id, user(auth));
        PageRequest pageReq = PageRequest.of(page, size, Sort.by("createdAt").descending());

        List<SyncedDocumentResponse> docs;
        if (status != null) {
            docs = documentRepository.findAllByRegistrationAndIndexStatusAndDeletedAtIsNull(reg, status, pageReq)
                    .getContent().stream().map(this::toDocResponse).toList();
        } else if (priority != null) {
            docs = documentRepository.findAllByRegistrationAndPriorityAndDeletedAtIsNull(reg, priority, pageReq)
                    .getContent().stream().map(this::toDocResponse).toList();
        } else {
            docs = documentRepository.findAllByRegistrationAndDeletedAtIsNull(reg, pageReq)
                    .getContent().stream().map(this::toDocResponse).toList();
        }
        return ResponseEntity.ok(docs);
    }

    /** Change the indexing priority of a single document. */
    @PatchMapping("/sources/{id}/documents/{docId}/priority")
    public ResponseEntity<Void> updatePriority(
            @PathVariable String id,
            @PathVariable String docId,
            @RequestBody Map<String, String> body,
            Authentication auth) {
        IndexPriority priority = IndexPriority.valueOf(body.get("priority").toUpperCase());
        registrationService.updatePriority(id, docId, priority, user(auth));
        return ResponseEntity.noContent().build();
    }

    // -----------------------------------------------------------------------
    // Helpers
    // -----------------------------------------------------------------------

    private User user(Authentication auth) {
        if (auth == null || !auth.isAuthenticated() || "anonymousUser".equals(auth.getPrincipal())) {
            throw new RuntimeException("Authentication required");
        }
        return (User) auth.getPrincipal();
    }

    private SyncJobResponse toJobResponse(SyncJob job) {
        return SyncJobResponse.builder()
                .id(job.getId())
                .status(job.getStatus())
                .retryCount(job.getRetryCount())
                .startedAt(job.getStartedAt())
                .finishedAt(job.getFinishedAt())
                .documentsDiscovered(job.getDocumentsDiscovered() != null ? job.getDocumentsDiscovered() : 0)
                .documentsIndexed(job.getDocumentsIndexed() != null ? job.getDocumentsIndexed() : 0)
                .documentsSkipped(job.getDocumentsSkipped() != null ? job.getDocumentsSkipped() : 0)
                .documentsDuplicate(job.getDocumentsDuplicate() != null ? job.getDocumentsDuplicate() : 0)
                .documentsDeindexed(job.getDocumentsDeindexed() != null ? job.getDocumentsDeindexed() : 0)
                .errorMessage(job.getErrorMessage())
                .build();
    }

    private SyncedDocumentResponse toDocResponse(com.miniorange.legalai.entity.SyncedDocument doc) {
        return SyncedDocumentResponse.builder()
                .docId(doc.getId())
                .externalId(doc.getExternalId())
                .title(doc.getTitle())
                .url(doc.getUrl())
                .contentType(doc.getContentType())
                .priority(doc.getPriority())
                .indexStatus(doc.getIndexStatus())
                .authorityScore(doc.getAuthorityScore())
                .lastModifiedExternal(doc.getLastModifiedExternal())
                .lastIndexedAt(doc.getLastIndexedAt())
                .skipReason(doc.getSkipReason())
                .build();
    }

    @Data
    @Builder
    public static class SyncedDocumentResponse {
        private String docId;
        private String externalId;
        private String title;
        private String url;
        private String contentType;
        private IndexPriority priority;
        private IndexStatus indexStatus;
        private Float authorityScore;
        private Instant lastModifiedExternal;
        private Instant lastIndexedAt;
        private String skipReason;
    }
}
