package com.miniorange.legalai.service;

import com.miniorange.legalai.client.PythonIndexClient;
import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.Document;
import com.miniorange.legalai.entity.PolicyDocument;
import com.miniorange.legalai.entity.PolicyFolder;
import com.miniorange.legalai.entity.ResearchSession;
import com.miniorange.legalai.entity.SyncedDocument;
import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.AuditAction;
import com.miniorange.legalai.repository.ConnectorCredentialRepository;
import com.miniorange.legalai.repository.ConnectorRegistrationRepository;
import com.miniorange.legalai.repository.DocumentRepository;
import com.miniorange.legalai.repository.MatterRepository;
import com.miniorange.legalai.repository.PolicyDocumentRepository;
import com.miniorange.legalai.repository.PolicyFolderRepository;
import com.miniorange.legalai.repository.ProjectRepository;
import com.miniorange.legalai.repository.ResearchMessageRepository;
import com.miniorange.legalai.repository.ResearchSessionRepository;
import com.miniorange.legalai.repository.SyncJobRepository;
import com.miniorange.legalai.repository.SyncedDocumentRepository;
import com.miniorange.legalai.repository.UserRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * DPDP data-erasure path: hard-deletes ALL data belonging to a tenant workspace —
 * policy library (rows + files + vector index), uploaded contracts (rows + files),
 * connector registrations (credentials, sync jobs, synced docs + vector index),
 * research chat history, matters and projects.
 *
 * Audit logs are intentionally RETAINED (compliance trail); the purge itself is
 * recorded as a DATA_PURGE audit entry.
 */
@Service
public class TenantDataPurgeService {

    private static final Logger log = LoggerFactory.getLogger(TenantDataPurgeService.class);

    private final PolicyFolderRepository folderRepository;
    private final PolicyDocumentRepository policyDocumentRepository;
    private final DocumentRepository documentRepository;
    private final UserRepository userRepository;
    private final ConnectorRegistrationRepository registrationRepository;
    private final SyncedDocumentRepository syncedDocumentRepository;
    private final SyncJobRepository syncJobRepository;
    private final ConnectorCredentialRepository credentialRepository;
    private final ResearchSessionRepository researchSessionRepository;
    private final ResearchMessageRepository researchMessageRepository;
    private final MatterRepository matterRepository;
    private final ProjectRepository projectRepository;
    private final PythonIndexClient pythonIndexClient;
    private final AuditService auditService;
    private final Path uploadRoot;

    public TenantDataPurgeService(PolicyFolderRepository folderRepository,
                                  PolicyDocumentRepository policyDocumentRepository,
                                  DocumentRepository documentRepository,
                                  UserRepository userRepository,
                                  ConnectorRegistrationRepository registrationRepository,
                                  SyncedDocumentRepository syncedDocumentRepository,
                                  SyncJobRepository syncJobRepository,
                                  ConnectorCredentialRepository credentialRepository,
                                  ResearchSessionRepository researchSessionRepository,
                                  ResearchMessageRepository researchMessageRepository,
                                  MatterRepository matterRepository,
                                  ProjectRepository projectRepository,
                                  PythonIndexClient pythonIndexClient,
                                  AuditService auditService,
                                  @Value("${app.upload.dir:uploads}") String uploadDir) {
        this.folderRepository = folderRepository;
        this.policyDocumentRepository = policyDocumentRepository;
        this.documentRepository = documentRepository;
        this.userRepository = userRepository;
        this.registrationRepository = registrationRepository;
        this.syncedDocumentRepository = syncedDocumentRepository;
        this.syncJobRepository = syncJobRepository;
        this.credentialRepository = credentialRepository;
        this.researchSessionRepository = researchSessionRepository;
        this.researchMessageRepository = researchMessageRepository;
        this.matterRepository = matterRepository;
        this.projectRepository = projectRepository;
        this.pythonIndexClient = pythonIndexClient;
        this.auditService = auditService;
        this.uploadRoot = Paths.get(uploadDir).toAbsolutePath().normalize();
    }

    /** Purge every piece of tenant data. Returns per-category deletion counts. */
    @Transactional
    public Map<String, Integer> purgeTenantData(User actor) {
        Tenant tenant = actor.getTenant();
        if (tenant == null) {
            throw new IllegalStateException("User has no tenant workspace to purge");
        }
        String tenantId = tenant.getId();
        log.warn("DATA PURGE started for tenant {} ({}) by {}", tenantId, tenant.getName(), actor.getEmailId());

        Map<String, Integer> summary = new LinkedHashMap<>();
        summary.put("policyDocuments", purgePolicyLibrary(tenant, tenantId));
        summary.put("connectorDocuments", purgeConnectors(tenant, tenantId));

        int contracts = 0;
        int researchSessions = 0;
        for (User member : userRepository.findAllByTenant(tenant)) {
            contracts += purgeContracts(member);
            researchSessions += purgeResearchHistory(member);
        }
        summary.put("contracts", contracts);
        summary.put("researchSessions", researchSessions);

        List<com.miniorange.legalai.entity.Matter> matters =
                matterRepository.findAllByTenantIdOrderByCreatedAtDesc(tenantId);
        matterRepository.deleteAll(matters);
        summary.put("matters", matters.size());

        List<com.miniorange.legalai.entity.Project> projects =
                projectRepository.findAllByTenantIdOrderByCreatedAtDesc(tenantId);
        projectRepository.deleteAll(projects);
        summary.put("projects", projects.size());

        auditService.log(actor, AuditAction.DATA_PURGE, "tenant", tenantId,
                tenant.getName() + " — " + summary);
        log.warn("DATA PURGE completed for tenant {}: {}", tenantId, summary);
        return summary;
    }

    /** Policy library: deindex from document-mcp, delete files on disk, hard-delete rows. */
    private int purgePolicyLibrary(Tenant tenant, String tenantId) {
        List<PolicyDocument> docs = policyDocumentRepository.findAllByTenantId(tenantId);
        for (PolicyDocument doc : docs) {
            try { pythonIndexClient.deindex(tenantId, doc.getExternalId()); } catch (Exception ignored) {}
            deleteQuietly(uploadRoot.resolve(doc.getStoragePath()));
        }
        policyDocumentRepository.deleteAll(docs);
        List<PolicyFolder> folders = folderRepository.findAllByTenantOrderByCreatedAtAsc(tenant);
        folderRepository.deleteAll(folders);
        deleteDirectoryQuietly(uploadRoot.resolve("policies").resolve(tenantId));
        return docs.size();
    }

    /** Connector data: deindex synced docs, then registrations + credentials + jobs. */
    private int purgeConnectors(Tenant tenant, String tenantId) {
        int count = 0;
        for (ConnectorRegistration reg : registrationRepository.findAllByTenant(tenant)) {
            List<SyncedDocument> docs = syncedDocumentRepository.findAllByRegistration(reg);
            for (SyncedDocument doc : docs) {
                try {
                    pythonIndexClient.deindex(tenantId, ConnectorSyncService.stablePolicyId(doc.getExternalId()));
                } catch (Exception ignored) {}
            }
            count += docs.size();
            syncedDocumentRepository.deleteAllByRegistration(reg);
            syncJobRepository.deleteAllByRegistration(reg);
            credentialRepository.deleteByRegistration(reg);
            registrationRepository.delete(reg);
        }
        return count;
    }

    /** Uploaded contracts: delete file + containing directory, hard-delete rows. */
    private int purgeContracts(User member) {
        List<Document> docs = documentRepository.findAllByOwner(member);
        for (Document doc : docs) {
            if (doc.getFilePath() != null) {
                Path file = Paths.get(doc.getFilePath());
                deleteQuietly(file);
                deleteDirectoryQuietly(file.getParent());
            }
        }
        documentRepository.deleteAll(docs);
        return docs.size();
    }

    /** Research chat history: messages first, then sessions. */
    private int purgeResearchHistory(User member) {
        List<ResearchSession> sessions = researchSessionRepository.findAllByUser(member);
        for (ResearchSession session : sessions) {
            researchMessageRepository.deleteAll(
                    researchMessageRepository.findAllBySessionOrderByCreatedAtAsc(session));
        }
        researchSessionRepository.deleteAll(sessions);
        return sessions.size();
    }

    private void deleteQuietly(Path path) {
        if (path == null) return;
        try { Files.deleteIfExists(path); } catch (IOException ignored) {}
    }

    /** Delete a directory tree without following symlinks outside it; best-effort. */
    private void deleteDirectoryQuietly(Path dir) {
        if (dir == null || !Files.exists(dir)) return;
        try (var walk = Files.walk(dir)) {
            walk.sorted(java.util.Comparator.reverseOrder()).forEach(this::deleteQuietly);
        } catch (IOException ignored) {}
    }
}
