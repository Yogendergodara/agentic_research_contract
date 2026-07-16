package com.miniorange.legalai.service;

import com.miniorange.legalai.client.PythonIndexClient;
import com.miniorange.legalai.dto.ExtractionResult;
import com.miniorange.legalai.dto.SyncPoliciesRequest;
import com.miniorange.legalai.entity.*;
import com.miniorange.legalai.entity.enums.*;
import com.miniorange.legalai.repository.*;
import com.miniorange.legalai.service.connector.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.context.annotation.Lazy;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.ExecutorService;

/**
 * Orchestrates all connector sync jobs.
 * The scheduler scans for due sources; individual jobs run on virtual threads.
 */
@Service
public class ConnectorSyncService {

    private static final Logger log = LoggerFactory.getLogger(ConnectorSyncService.class);

    private static final int MAX_BATCH_DOCS  = 50;
    private static final long MAX_BATCH_CHARS = 1_000_000L; // ~1 MB of text

    /** Holds a document that has passed all gates and is ready to be sent to Python. */
    private record IndexEntry(SyncedDocument doc, String externalId, String title, String text) {}

    private final ConnectorRegistrationRepository registrationRepository;
    private final SyncedDocumentRepository documentRepository;
    private final SyncJobRepository syncJobRepository;
    private final ConnectorCredentialRepository credentialRepository;
    private final OAuthService oauthService;
    private final DocumentExtractionService extractionService;
    private final PythonIndexClient pythonIndexClient;
    private final ConnectorMetricsService metrics;
    private final ExecutorService syncExecutor;

    // Self-reference through Spring proxy so @Transactional works when called from executor threads
    @Lazy
    @Autowired
    private ConnectorSyncService self;

    // Connector adapter registry
    private final Map<ConnectorType, DocumentConnector> connectors;

    public ConnectorSyncService(ConnectorRegistrationRepository registrationRepository,
                                 SyncedDocumentRepository documentRepository,
                                 SyncJobRepository syncJobRepository,
                                 ConnectorCredentialRepository credentialRepository,
                                 OAuthService oauthService,
                                 DocumentExtractionService extractionService,
                                 PythonIndexClient pythonIndexClient,
                                 ConnectorMetricsService metrics,
                                 @Qualifier("syncExecutor") ExecutorService syncExecutor,
                                 ConfluenceConnector confluenceConnector,
                                 SharePointConnector sharePointConnector,
                                 GoogleDriveConnector googleDriveConnector,
                                 OneDriveConnector oneDriveConnector,
                                 DmsConnector dmsConnector) {
        this.registrationRepository = registrationRepository;
        this.documentRepository = documentRepository;
        this.syncJobRepository = syncJobRepository;
        this.credentialRepository = credentialRepository;
        this.oauthService = oauthService;
        this.extractionService = extractionService;
        this.pythonIndexClient = pythonIndexClient;
        this.metrics = metrics;
        this.syncExecutor = syncExecutor;

        this.connectors = new EnumMap<>(ConnectorType.class);
        this.connectors.put(ConnectorType.CONFLUENCE,   confluenceConnector);
        this.connectors.put(ConnectorType.SHAREPOINT,   sharePointConnector);
        this.connectors.put(ConnectorType.GOOGLE_DRIVE, googleDriveConnector);
        this.connectors.put(ConnectorType.ONEDRIVE,     oneDriveConnector);
        this.connectors.put(ConnectorType.DMS,          dmsConnector);
    }

    /**
     * Trigger a manual sync for a specific source. Returns the new SyncJob ID.
     */
    @Transactional
    public String triggerSync(String registrationId) {
        ConnectorRegistration reg = registrationRepository.findById(registrationId)
                .orElseThrow(() -> new RuntimeException("Registration not found: " + registrationId));

        // Don't queue a second job if one is already active for this registration
        if (syncJobRepository.existsByRegistrationAndStatusIn(
                reg, List.of(SyncStatus.QUEUED, SyncStatus.RUNNING))) {
            log.info("Sync already active for registration {} - skipping duplicate trigger", registrationId);
            return null;
        }

        SyncJob job = new SyncJob();
        job.setRegistration(reg);
        job.setStatus(SyncStatus.QUEUED);
        SyncJob saved = syncJobRepository.save(job);

        // Submit AFTER commit so the job row is visible to the executor thread
        String savedId = saved.getId();
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCommit() {
                syncExecutor.submit(() -> self.runSyncJob(savedId));
            }
        });
        return savedId;
    }

    /**
     * Scheduled scan: find sources due for sync and submit each as a virtual-thread job.
     */
    @Scheduled(fixedDelayString = "${connector.sync.scheduler-interval-ms:60000}")
    public void scheduledScan() {
        List<ConnectorRegistration> due = registrationRepository.findDueForSync(Instant.now());
        for (ConnectorRegistration reg : due) {
            try {
                triggerSync(reg.getId());
            } catch (Exception e) {
                log.warn("Failed to schedule sync for registration {}: {}", reg.getId(), e.getMessage());
            }
        }
    }

    // -----------------------------------------------------------------------
    // Core sync loop
    // -----------------------------------------------------------------------

    @Transactional
    public void runSyncJob(String jobId) {
        log.info("runSyncJob starting - jobId={}", jobId);
        SyncJob job = syncJobRepository.findById(jobId)
                .orElseThrow(() -> new RuntimeException("SyncJob not found: " + jobId));
        ConnectorRegistration reg = job.getRegistration();

        job.setStatus(SyncStatus.RUNNING);
        job.setStartedAt(Instant.now());
        syncJobRepository.save(job);

        long startTime = System.currentTimeMillis();

        try {
            // Get fresh access token
            log.info("[Sync] jobId={} - loading credential", jobId);
            ConnectorCredential credential = reg.getId() != null
                    ? loadCredential(reg)
                    : null;
            log.info("[Sync] jobId={} - credential loaded ({}), refreshing token", jobId,
                    credential != null ? "present" : "missing");
            String accessToken = oauthService.refreshTokenIfNeeded(reg, credential);
            log.info("[Sync] jobId={} - token ready (length={}), calling fetchChanges", jobId, accessToken.length());

            DocumentConnector connector = connectors.get(reg.getType());
            if (connector == null) throw new RuntimeException("No connector for type: " + reg.getType());

            List<ConnectorDocument> changes = connector.fetchChanges(reg, accessToken, reg.getDeltaToken());
            job.setDocumentsDiscovered(changes.size());

            // Track external IDs seen in this sync to detect soft-deletes
            Set<String> seenExternalIds = new HashSet<>();

            // Collect documents that pass all gates — sent to Python as one batch
            List<IndexEntry> toIndex = new ArrayList<>();

            int batchSize = reg.getSyncBatchSize();
            int batchDelay = reg.getSyncBatchDelayMs();
            int processedInBatch = 0;

            for (ConnectorDocument doc : changes) {
                if (doc.isDeleted()) {
                    handleDeleted(doc, reg, job);
                } else {
                    seenExternalIds.add(doc.getExternalId());
                    processDocument(doc, reg, job, credential).ifPresent(toIndex::add);
                }

                processedInBatch++;
                if (processedInBatch >= batchSize) {
                    processedInBatch = 0;
                    syncJobRepository.save(job);
                    if (batchDelay > 0) {
                        Thread.sleep(batchDelay);
                    }
                }
            }

            // Send all gate-passing documents to Python in one batched call
            if (!toIndex.isEmpty()) {
                batchIndex(toIndex, reg, job);
            }

            // Soft-delete documents no longer in source
            if (!seenExternalIds.isEmpty()) {
                List<SyncedDocument> stale = documentRepository
                        .findByRegistrationAndExternalIdNotIn(reg, new ArrayList<>(seenExternalIds));
                for (SyncedDocument staleDoc : stale) {
                    staleDoc.setDeletedAt(Instant.now());
                    staleDoc.setIndexStatus(IndexStatus.DEINDEXED);
                    documentRepository.save(staleDoc);
                    try { pythonIndexClient.deindex(reg.getTenant().getId(), stablePolicyId(staleDoc.getExternalId())); } catch (Exception ignored) {}
                    job.setDocumentsDeindexed(job.getDocumentsDeindexed() + 1);
                }
            }

            // Persist new delta token and schedule next sync
            String newDeltaToken = connector.getNewDeltaToken();
            reg.setDeltaToken(newDeltaToken);
            reg.setLastSyncedAt(Instant.now());
            reg.setNextSyncAt(Instant.now().plusSeconds(reg.getSyncIntervalMinutes() * 60L));
            registrationRepository.save(reg);

            job.setStatus(SyncStatus.COMPLETED);
            metrics.recordSyncDuration(reg.getType().name(), System.currentTimeMillis() - startTime);

        } catch (Exception e) {
            log.error("Sync job {} failed: {}", jobId, e.getMessage(), e);
            job.setRetryCount(job.getRetryCount() + 1);
            job.setStatus(job.getRetryCount() < job.getMaxRetries() ? SyncStatus.RETRYING : SyncStatus.FAILED);
            job.setErrorMessage(e.getMessage());
        } finally {
            job.setFinishedAt(Instant.now());
            syncJobRepository.save(job);
        }
    }

    /**
     * Runs all gate checks and text extraction for one document.
     * Returns an IndexEntry if the document should be sent to Python, or empty if skipped/errored.
     * Does NOT call Python — the caller collects entries and sends them as a batch.
     */
    private Optional<IndexEntry> processDocument(ConnectorDocument doc, ConnectorRegistration reg,
                                                   SyncJob job, ConnectorCredential credential) {
        try {
            // Gate 1: ETag + lastModified check — skip download if source hasn't changed
            Optional<SyncedDocument> existing = documentRepository
                    .findByRegistrationAndExternalId(reg, doc.getExternalId());

            if (existing.isPresent()) {
                SyncedDocument stored = existing.get();
                boolean contentUnchanged = doc.getExternalEtag() != null
                        && doc.getExternalEtag().equals(stored.getExternalEtag())
                        && doc.getLastModified() != null
                        && doc.getLastModified().equals(stored.getLastModifiedExternal());
                boolean alreadyIndexed = stored.getIndexStatus() == IndexStatus.INDEXED
                        || stored.getIndexStatus() == IndexStatus.SKIPPED;
                if (contentUnchanged && alreadyIndexed) {
                    stored.setLastModifiedExternal(doc.getLastModified());
                    documentRepository.save(stored);
                    job.setDocumentsSkipped(job.getDocumentsSkipped() + 1);
                    return Optional.empty();
                }
            }

            // Eligibility check: size + content type
            if (!extractionService.isEligible(doc.getContentType(), doc.getSizeBytes(), reg.getMaxFileSizeMb())) {
                upsertSyncedDocument(existing, doc, reg, IndexStatus.SKIPPED, "file_too_large_or_unsupported", null, null);
                job.setDocumentsSkipped(job.getDocumentsSkipped() + 1);
                metrics.recordSkip(reg.getType().name(), "file_too_large_or_unsupported");
                return Optional.empty();
            }

            // Extract text
            ExtractionResult extraction = extractionService.extract(doc.getContent(), doc.getContentType(), doc.getTitle());
            if (!extraction.isSuccess() || extraction.getText().isBlank()) {
                upsertSyncedDocument(existing, doc, reg, IndexStatus.ERROR, extraction.getErrorMessage(), null, null);
                job.setDocumentsSkipped(job.getDocumentsSkipped() + 1);
                return Optional.empty();
            }

            // Gate 2: content hash — skip Python call if text unchanged AND already indexed
            String contentHash = sha256(extraction.getText());
            if (existing.isPresent() && contentHash.equals(existing.get().getContentHash())
                    && (existing.get().getIndexStatus() == IndexStatus.INDEXED
                        || existing.get().getIndexStatus() == IndexStatus.SKIPPED)) {
                SyncedDocument stored = existing.get();
                stored.setLastModifiedExternal(doc.getLastModified());
                stored.setExternalEtag(doc.getExternalEtag());
                documentRepository.save(stored);
                job.setDocumentsSkipped(job.getDocumentsSkipped() + 1);
                return Optional.empty();
            }

            // Tenant-scoped dedup: same content already indexed from another source
            String tenantId = reg.getTenant().getId();
            Optional<SyncedDocument> canonical = documentRepository
                    .findFirstByTenantIdAndContentHash(tenantId, contentHash);

            if (canonical.isPresent() && !canonical.get().getExternalId().equals(doc.getExternalId())) {
                SyncedDocument dup = upsertSyncedDocument(existing, doc, reg, IndexStatus.SKIPPED, null, contentHash, null);
                dup.setCanonicalDoc(canonical.get());
                documentRepository.save(dup);
                job.setDocumentsDuplicate(job.getDocumentsDuplicate() + 1);
                return Optional.empty();
            }

            // Passed all gates — save as PENDING and queue for batch send
            SyncedDocument syncedDoc = upsertSyncedDocument(existing, doc, reg,
                    IndexStatus.PENDING, null, contentHash, extraction);

            return Optional.of(new IndexEntry(syncedDoc, doc.getExternalId(), doc.getTitle(), extraction.getText()));

        } catch (Exception e) {
            log.warn("Failed to process document {} from {}: {}", doc.getExternalId(), reg.getId(), e.getMessage());
            metrics.recordFailed(reg.getType().name());
            return Optional.empty();
        }
    }

    /**
     * Sends collected IndexEntries to Python /tools/sync_policies in size-capped sub-batches.
     * Marks each document INDEXED on success, ERROR on failure.
     */
    private void batchIndex(List<IndexEntry> entries, ConnectorRegistration reg, SyncJob job) {
        String tenantId = reg.getTenant().getId();

        for (List<IndexEntry> batch : splitBatches(entries)) {
            List<SyncPoliciesRequest.PolicyDoc> policyDocs = batch.stream()
                    .map(e -> SyncPoliciesRequest.PolicyDoc.builder()
                            .documentId(stablePolicyId(e.externalId()))
                            .title(e.title() != null ? e.title() : "")
                            .text(e.text())
                            .build())
                    .toList();

            SyncPoliciesRequest request = SyncPoliciesRequest.builder()
                    .tenantId(tenantId)
                    .policies(policyDocs)
                    .replacePolicies(false)
                    .source("java-sync")
                    .build();

            try {
                pythonIndexClient.syncPolicies(request);
                Instant now = Instant.now();
                for (IndexEntry entry : batch) {
                    entry.doc().setIndexStatus(IndexStatus.INDEXED);
                    entry.doc().setLastIndexedAt(now);
                    documentRepository.save(entry.doc());
                    metrics.recordIndexed(reg.getType().name());
                    job.setDocumentsIndexed(job.getDocumentsIndexed() + 1);
                }
                log.info("[Sync] Batch of {} docs indexed for tenant {}", batch.size(), tenantId);
            } catch (Exception e) {
                log.error("[Sync] sync_policies batch failed for tenant {}: {}", tenantId, e.getMessage());
                for (IndexEntry entry : batch) {
                    entry.doc().setIndexStatus(IndexStatus.ERROR);
                    documentRepository.save(entry.doc());
                    metrics.recordFailed(reg.getType().name());
                }
            }
        }
    }

    /**
     * Stable UUID for a connector document. document-mcp registers policies under
     * policy_ref = this id, so deindex must derive it the same way as batchIndex.
     * Public: the DPDP tenant purge must derive the same ids to deindex.
     */
    public static String stablePolicyId(String externalId) {
        return UUID.nameUUIDFromBytes(externalId.getBytes(StandardCharsets.UTF_8)).toString();
    }

    /** Splits entries into sub-batches capped by document count and total text size. */
    private List<List<IndexEntry>> splitBatches(List<IndexEntry> entries) {
        List<List<IndexEntry>> batches = new ArrayList<>();
        List<IndexEntry> current = new ArrayList<>();
        long currentChars = 0;

        for (IndexEntry entry : entries) {
            long docChars = entry.text().length();
            if (!current.isEmpty() &&
                    (current.size() >= MAX_BATCH_DOCS || currentChars + docChars > MAX_BATCH_CHARS)) {
                batches.add(current);
                current = new ArrayList<>();
                currentChars = 0;
            }
            current.add(entry);
            currentChars += docChars;
        }
        if (!current.isEmpty()) batches.add(current);
        return batches;
    }

    private void handleDeleted(ConnectorDocument doc, ConnectorRegistration reg, SyncJob job) {
        documentRepository.findByRegistrationAndExternalId(reg, doc.getExternalId())
                .ifPresent(stored -> {
                    stored.setDeletedAt(Instant.now());
                    stored.setIndexStatus(IndexStatus.DEINDEXED);
                    documentRepository.save(stored);
                    try { pythonIndexClient.deindex(reg.getTenant().getId(), stablePolicyId(doc.getExternalId())); } catch (Exception ignored) {}
                    job.setDocumentsDeindexed(job.getDocumentsDeindexed() + 1);
                });
    }

    private SyncedDocument upsertSyncedDocument(Optional<SyncedDocument> existing,
                                                  ConnectorDocument doc,
                                                  ConnectorRegistration reg,
                                                  IndexStatus status,
                                                  String skipReason,
                                                  String contentHash,
                                                  ExtractionResult extraction) {
        SyncedDocument stored = existing.orElseGet(SyncedDocument::new);
        stored.setRegistration(reg);
        stored.setTenantId(reg.getTenant().getId());
        stored.setExternalId(doc.getExternalId());
        stored.setExternalEtag(doc.getExternalEtag());
        stored.setUrl(doc.getUrl());
        stored.setTitle(doc.getTitle());
        stored.setContentType(doc.getContentType());
        stored.setIndexStatus(status);
        stored.setSkipReason(skipReason);
        stored.setAclJson(doc.getAclJson());
        stored.setLastModifiedExternal(doc.getLastModified());
        stored.setDeletedAt(null);
        if (contentHash != null) stored.setContentHash(contentHash);
        if (stored.getAuthorityScore() == null) stored.setAuthorityScore(reg.getAuthorityScore());
        return documentRepository.save(stored);
    }

    private ConnectorCredential loadCredential(ConnectorRegistration reg) {
        return credentialRepository.findByRegistration(reg).orElse(null);
    }

    private String sha256(String text) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder();
            for (byte b : hash) hex.append(String.format("%02x", b));
            return hex.toString();
        } catch (Exception e) {
            return text.hashCode() + "";
        }
    }
}
