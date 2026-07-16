package com.miniorange.legalai.service;

import com.miniorange.legalai.dto.ConnectorSourceResponse;
import com.miniorange.legalai.dto.InitiateConnectRequest;
import com.miniorange.legalai.dto.InitiateConnectResponse;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.ConnectorType;
import com.miniorange.legalai.entity.enums.IndexPriority;
import com.miniorange.legalai.entity.enums.IndexStatus;
import com.miniorange.legalai.repository.ConnectorCredentialRepository;
import com.miniorange.legalai.repository.ConnectorRegistrationRepository;
import com.miniorange.legalai.repository.SyncJobRepository;
import com.miniorange.legalai.repository.SyncedDocumentRepository;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.util.List;
import java.util.stream.Collectors;

@Service
@Transactional
public class ConnectorRegistrationService {

    private final ConnectorRegistrationRepository registrationRepository;
    private final SyncedDocumentRepository documentRepository;
    private final ConnectorCredentialRepository credentialRepository;
    private final SyncJobRepository syncJobRepository;
    private final OAuthService oauthService;

    public ConnectorRegistrationService(ConnectorRegistrationRepository registrationRepository,
                                         SyncedDocumentRepository documentRepository,
                                         ConnectorCredentialRepository credentialRepository,
                                         SyncJobRepository syncJobRepository,
                                         OAuthService oauthService) {
        this.registrationRepository = registrationRepository;
        this.documentRepository     = documentRepository;
        this.credentialRepository   = credentialRepository;
        this.syncJobRepository      = syncJobRepository;
        this.oauthService           = oauthService;
    }

    /**
     * List all connected sources for the user's tenant, with document count summaries.
     */
    @Transactional(readOnly = true)
    public List<ConnectorSourceResponse> listSources(User user) {
        if (user.getTenant() == null) return List.of();
        return registrationRepository.findAllByTenant(user.getTenant()).stream()
                .map(reg -> toResponse(reg))
                .collect(Collectors.toList());
    }

    /**
     * For OAuth connectors: return the provider auth URL — no DB record is created yet.
     * The record is only created once the callback succeeds (inside OAuthService.handleCallback).
     * For DMS: create the record immediately (no OAuth redirect needed).
     */
    public InitiateConnectResponse initiateConnect(InitiateConnectRequest request, User user) {
        if (user.getTenant() == null) {
            throw new IllegalStateException("Knowledge connectors require an organisation account");
        }

        if (request.getType() == ConnectorType.DMS) {
            ConnectorRegistration reg = new ConnectorRegistration();
            reg.setTenant(user.getTenant());
            reg.setOwner(user);
            reg.setType(request.getType());
            reg.setName(request.getName());
            reg.setStatus("ACTIVE");
            reg.setBaseUrl(request.getBaseUrl());
            reg.setScopeConfigJson(request.getScopeConfigJson());
            if (request.getMaxFileSizeMb() != null) {
                reg.setMaxFileSizeMb(request.getMaxFileSizeMb());
            }
            reg.setNextSyncAt(Instant.now());
            ConnectorRegistration saved = registrationRepository.save(reg);
            return InitiateConnectResponse.builder()
                    .registrationId(saved.getId())
                    .status("ACTIVE")
                    .build();
        }

        String oauthUrl = oauthService.buildAuthorizationUrl(
                request.getType(),
                user.getTenant().getId(),
                String.valueOf(user.getId()),
                request.getName(),
                request.getBaseUrl(),
                request.getMaxFileSizeMb()
        );
        return InitiateConnectResponse.builder()
                .oauthUrl(oauthUrl)
                .status("PENDING_OAUTH")
                .build();
    }

    /**
     * Soft-disconnect: marks the source DISCONNECTED so syncs stop but history is preserved.
     */
    public void disconnect(String registrationId, User user) {
        ConnectorRegistration reg = findOwnedOrThrow(registrationId, user);
        reg.setStatus("DISCONNECTED");
        registrationRepository.save(reg);
    }

    /**
     * Hard-delete: permanently removes the registration and all associated data
     * (credentials, synced documents, sync jobs).
     */
    public void deleteSource(String registrationId, User user) {
        ConnectorRegistration reg = findOwnedOrThrow(registrationId, user);
        syncJobRepository.deleteAllByRegistration(reg);
        documentRepository.deleteAllByRegistration(reg);
        credentialRepository.deleteByRegistration(reg);
        registrationRepository.delete(reg);
    }

    @Transactional(readOnly = true)
    public ConnectorRegistration findOwnedOrThrow(String registrationId, User user) {
        return registrationRepository.findByIdAndTenant(registrationId, user.getTenant())
                .orElseThrow(() -> new RuntimeException("Source not found: " + registrationId));
    }

    /**
     * Reconnect a DISCONNECTED source — resumes syncing using existing stored credentials.
     */
    public void reconnect(String registrationId, User user) {
        ConnectorRegistration reg = findOwnedOrThrow(registrationId, user);
        reg.setStatus("ACTIVE");
        reg.setNextSyncAt(Instant.now());
        registrationRepository.save(reg);
    }

    /**
     * Persist the scope config for a registration (which spaces/labels to sync).
     */
    public void updateScopeConfig(String id, User user, String scopeConfigJson) {
        ConnectorRegistration reg = findOwnedOrThrow(id, user);
        reg.setScopeConfigJson(scopeConfigJson);
        registrationRepository.save(reg);
    }

    /**
     * Update how often this source syncs. Accepted values: 1440 (daily), 10080 (weekly), 43200 (monthly).
     * Also advances nextSyncAt so the change takes effect immediately.
     */
    public void updateSyncSchedule(String id, User user, int intervalMinutes) {
        if (intervalMinutes < 1440) {
            throw new IllegalArgumentException("Minimum sync interval is 1440 minutes (daily)");
        }
        ConnectorRegistration reg = findOwnedOrThrow(id, user);
        reg.setSyncIntervalMinutes(intervalMinutes);
        if (reg.getLastSyncedAt() != null) {
            reg.setNextSyncAt(reg.getLastSyncedAt().plusSeconds(intervalMinutes * 60L));
        }
        registrationRepository.save(reg);
    }

    /**
     * Change the priority of a specific synced document.
     * If promoted to HIGH and currently PENDING, will be picked up by the next sync cycle.
     */
    public void updatePriority(String registrationId, String docId, IndexPriority priority, User user) {
        findOwnedOrThrow(registrationId, user);
        documentRepository.findById(docId).ifPresent(doc -> {
            doc.setPriority(priority);
            documentRepository.save(doc);
        });
    }

    /**
     * Return the IDs of all ACTIVE sources for a tenant, used to enrich NormalizedPayload.
     */
    @Transactional(readOnly = true)
    public List<String> getActiveSourceIds(User user) {
        if (user.getTenant() == null) return List.of();
        return registrationRepository.findAllByTenantAndStatus(user.getTenant(), "ACTIVE")
                .stream()
                .map(ConnectorRegistration::getId)
                .collect(Collectors.toList());
    }

    // -----------------------------------------------------------------------
    // Mapping
    // -----------------------------------------------------------------------

    private ConnectorSourceResponse toResponse(ConnectorRegistration reg) {
        return ConnectorSourceResponse.builder()
                .id(reg.getId())
                .type(reg.getType())
                .name(reg.getName())
                .status(reg.getStatus())
                .authorityScore(reg.getAuthorityScore())
                .lastSyncedAt(reg.getLastSyncedAt())
                .nextSyncAt(reg.getNextSyncAt())
                .docsIndexed(documentRepository.countByRegistrationAndIndexStatus(reg, IndexStatus.INDEXED))
                .docsPending(documentRepository.countByRegistrationAndIndexStatus(reg, IndexStatus.PENDING))
                .docsSkipped(documentRepository.countByRegistrationAndIndexStatus(reg, IndexStatus.SKIPPED))
                .docsError(documentRepository.countByRegistrationAndIndexStatus(reg, IndexStatus.ERROR))
                .scopeConfigJson(reg.getScopeConfigJson())
                .syncIntervalMinutes(reg.getSyncIntervalMinutes())
                .build();
    }
}
