package com.miniorange.legalai.service;

import com.miniorange.legalai.client.PythonIndexClient;
import com.miniorange.legalai.dto.ExtractionResult;
import com.miniorange.legalai.dto.IndexRequest;
import com.miniorange.legalai.dto.PolicyDocumentResponse;
import com.miniorange.legalai.dto.PolicyFolderResponse;
import com.miniorange.legalai.entity.PolicyDocument;
import com.miniorange.legalai.entity.PolicyFolder;
import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.AuditAction;
import com.miniorange.legalai.entity.enums.IndexStatus;
import com.miniorange.legalai.repository.DocumentRepository;
import com.miniorange.legalai.repository.PolicyDocumentRepository;
import com.miniorange.legalai.repository.PolicyFolderRepository;
import com.miniorange.legalai.repository.TenantRepository;
import com.miniorange.legalai.repository.UserRepository;
import com.miniorange.legalai.util.FileTypeValidator;
import org.apache.tika.Tika;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@Service
@Transactional
public class PolicyService {

    private static final Logger log = LoggerFactory.getLogger(PolicyService.class);

    private final PolicyFolderRepository folderRepository;
    private final PolicyDocumentRepository documentRepository;
    private final DocumentRepository contractDocumentRepository;
    private final DocumentExtractionService extractionService;
    private final PythonIndexClient pythonIndexClient;
    private final AuditService auditService;
    private final TenantRepository tenantRepository;
    private final UserRepository userRepository;
    private final Path uploadRoot;
    private final long tenantStorageQuotaBytes;
    /** Indexing runs off the request thread — document-mcp chunk+embed can take minutes. */
    private final ExecutorService indexExecutor = Executors.newVirtualThreadPerTaskExecutor();

    public PolicyService(PolicyFolderRepository folderRepository,
                         PolicyDocumentRepository documentRepository,
                         DocumentRepository contractDocumentRepository,
                         DocumentExtractionService extractionService,
                         PythonIndexClient pythonIndexClient,
                         AuditService auditService,
                         TenantRepository tenantRepository,
                         UserRepository userRepository,
                         @Value("${app.upload.dir:uploads}") String uploadDir,
                         @Value("${app.tenant.storage-quota-mb:5120}") long tenantStorageQuotaMb) {
        this.folderRepository = folderRepository;
        this.documentRepository = documentRepository;
        this.contractDocumentRepository = contractDocumentRepository;
        this.extractionService = extractionService;
        this.pythonIndexClient = pythonIndexClient;
        this.auditService = auditService;
        this.tenantRepository = tenantRepository;
        this.userRepository = userRepository;
        this.uploadRoot = Paths.get(uploadDir).toAbsolutePath().normalize();
        this.tenantStorageQuotaBytes = tenantStorageQuotaMb * 1024 * 1024;
    }

    // ── Folders ───────────────────────────────────────────────────────────────

    @Transactional(readOnly = true)
    public List<PolicyFolderResponse> listFolders(User user) {
        Tenant tenant = requireTenant(user);
        return folderRepository.findAllByTenantOrderByCreatedAtAsc(tenant).stream()
                .map(f -> PolicyFolderResponse.builder()
                        .id(f.getId())
                        .name(f.getName())
                        .documentCount(documentRepository.countByFolderAndDeletedAtIsNull(f))
                        .createdAt(f.getCreatedAt())
                        .build())
                .toList();
    }

    public PolicyFolderResponse createFolder(String name, User user) {
        if (name == null || name.isBlank()) throw new IllegalArgumentException("Folder name is required");
        Tenant tenant = requireTenant(user);
        if (folderRepository.existsByNameAndTenant(name.trim(), tenant)) {
            throw new IllegalArgumentException("A folder with this name already exists");
        }
        PolicyFolder folder = new PolicyFolder();
        folder.setTenant(tenant);
        folder.setOwner(user);
        folder.setName(name.trim());
        PolicyFolder saved = folderRepository.save(folder);
        auditService.log(user, AuditAction.FOLDER_CREATE, "folder", saved.getId(), saved.getName());
        return PolicyFolderResponse.builder()
                .id(saved.getId())
                .name(saved.getName())
                .documentCount(0)
                .createdAt(saved.getCreatedAt())
                .build();
    }

    public void deleteFolder(String folderId, User user) {
        PolicyFolder folder = folderRepository.findByIdAndTenant(folderId, requireTenant(user))
                .orElseThrow(() -> new RuntimeException("Folder not found"));
        String folderName = folder.getName();
        List<PolicyDocument> docs =
                documentRepository.findAllByFolderAndDeletedAtIsNullOrderByCreatedAtDesc(folder);
        // Tombstone every policy in MCP first. Soft-delete only after all succeed
        // so a mid-folder MCP failure cannot hide rows while vectors remain live.
        for (PolicyDocument doc : docs) {
            pythonIndexClient.deindex(doc.getTenantId(), doc.getExternalId());
        }
        for (PolicyDocument doc : docs) {
            softDeleteLocal(doc);
        }
        folderRepository.delete(folder);
        auditService.log(user, AuditAction.FOLDER_DELETE, "folder", folderId, folderName);
    }

    // ── Documents ─────────────────────────────────────────────────────────────

    @Transactional(readOnly = true)
    public List<PolicyDocumentResponse> listDocuments(String folderId, User user) {
        PolicyFolder folder = folderRepository.findByIdAndTenant(folderId, requireTenant(user))
                .orElseThrow(() -> new RuntimeException("Folder not found"));
        return documentRepository.findAllByFolderAndDeletedAtIsNullOrderByCreatedAtDesc(folder).stream()
                .map(this::toResponse)
                .toList();
    }

    public PolicyDocumentResponse uploadDocument(String folderId, MultipartFile file, User user) throws IOException {
        PolicyFolder folder = folderRepository.findByIdAndTenant(folderId, requireTenant(user))
                .orElseThrow(() -> new RuntimeException("Folder not found"));
        String tenantIdForQuota = folder.getTenant().getId();
        enforceStorageQuota(tenantIdForQuota, file.getSize());

        // Sniff the actual bytes BEFORE writing anything to disk — the client-supplied
        // Content-Type header is trivially spoofable and must never be trusted alone.
        byte[] bytes = file.getBytes();
        String contentType = FileTypeValidator.detectAllowedType(bytes);
        if (contentType == null) {
            throw new IllegalArgumentException(
                    "File type not supported (detected: " + new Tika().detect(bytes) + ")");
        }

        String externalId = UUID.randomUUID().toString();
        String safeFilename = sanitizeFilename(Objects.requireNonNull(file.getOriginalFilename(), "filename required"));

        Path folderDir = uploadRoot.resolve("policies")
                .resolve(folder.getTenant().getId())
                .resolve(folderId);
        Files.createDirectories(folderDir);
        Path destination = folderDir.resolve(externalId + "_" + safeFilename);
        Files.write(destination, bytes);

        ExtractionResult extraction = extractionService.extract(bytes, contentType, safeFilename);

        PolicyDocument doc = new PolicyDocument();
        doc.setFolder(folder);
        doc.setTenantId(folder.getTenant().getId());
        doc.setExternalId(externalId);
        doc.setFilename(safeFilename);
        doc.setStoragePath(uploadRoot.relativize(destination).toString());
        doc.setContentType(contentType);
        doc.setSizeBytes(file.getSize());

        String tenantId = folder.getTenant().getId();
        if (!extraction.isSuccess() || extraction.getText() == null || extraction.getText().isBlank()) {
            doc.setIndexStatus(IndexStatus.ERROR);
            doc.setSkipReason(extraction.getErrorMessage() != null ? extraction.getErrorMessage() : "extraction_failed");
        } else {
            doc.setContentHash(sha256(extraction.getText()));
            doc.setIndexStatus(IndexStatus.PENDING);
        }

        PolicyDocument saved = documentRepository.save(doc);
        auditService.log(user, AuditAction.POLICY_UPLOAD, "policy", saved.getId(), safeFilename);

        if (saved.getIndexStatus() == IndexStatus.PENDING) {
            indexAsync(saved.getId(), externalId, tenantId, safeFilename, extraction.getText());
        }
        return toResponse(saved);
    }

    /**
     * Chunk+embed in document-mcp off the request thread. The response returns
     * immediately with PENDING; the list endpoint reflects INDEXED/ERROR when done.
     */
    private void indexAsync(String docDbId, String externalId, String tenantId, String title, String text) {
        indexExecutor.submit(() -> {
            IndexStatus status;
            String skipReason = null;
            try {
                pythonIndexClient.index(IndexRequest.builder()
                        .docId(externalId)
                        .tenantId(tenantId)
                        .title(title)
                        .text(text)
                        .build());
                status = IndexStatus.INDEXED;
            } catch (Exception e) {
                log.warn("Failed to index policy document {}: {}", externalId, e.getMessage());
                status = IndexStatus.ERROR;
                skipReason = "index_failed";
            }
            final IndexStatus finalStatus = status;
            final String finalSkipReason = skipReason;
            documentRepository.findById(docDbId).ifPresent(fresh -> {
                fresh.setIndexStatus(finalStatus);
                fresh.setSkipReason(finalSkipReason);
                if (finalStatus == IndexStatus.INDEXED) fresh.setLastIndexedAt(Instant.now());
                documentRepository.save(fresh);
            });
        });
    }

    public record DocumentResource(Path file, String contentType, String filename, long sizeBytes) {}

    @Transactional(readOnly = true)
    public DocumentResource getDocumentContent(String docId, User user) {
        PolicyDocument doc = documentRepository.findById(docId)
                .orElseThrow(() -> new RuntimeException("Document not found"));
        String tenantId = requireTenant(user).getId();
        if (!tenantId.equals(doc.getTenantId())) throw new RuntimeException("Forbidden");
        Path file = uploadRoot.resolve(doc.getStoragePath());
        if (!Files.exists(file)) throw new RuntimeException("File not found on disk");
        String ct = doc.getContentType() != null ? doc.getContentType() : "application/octet-stream";
        long size = doc.getSizeBytes() != null ? doc.getSizeBytes() : 0L;
        return new DocumentResource(file, ct, doc.getFilename(), size);
    }

    public void deleteDocument(String docId, User user) {
        PolicyDocument doc = documentRepository.findById(docId)
                .orElseThrow(() -> new RuntimeException("Document not found"));
        String tenantId = requireTenant(user).getId();
        if (!tenantId.equals(doc.getTenantId())) {
            throw new RuntimeException("Forbidden");
        }
        String filename = doc.getFilename();
        deindexAndSoftDelete(doc);
        auditService.log(user, AuditAction.POLICY_DELETE, "policy", docId, filename);
    }

    // ── Helpers ───────────────────────────────────────────────────────────────

    /**
     * Rejects the upload if it would push the tenant's total stored bytes
     * (policy library + contracts) over the configured quota. No running
     * counter column — computed from current rows, always consistent.
     */
    private void enforceStorageQuota(String tenantId, long incomingBytes) {
        long current = documentRepository.sumActiveSizeBytesByTenant(tenantId)
                + contractDocumentRepository.sumSizeBytesByTenant(tenantId);
        if (current + incomingBytes > tenantStorageQuotaBytes) {
            throw new IllegalArgumentException(
                    "Tenant storage quota exceeded (" + (tenantStorageQuotaBytes / (1024 * 1024)) + " MB limit)");
        }
    }

    /** Solo users registered before personal-tenant provisioning need a workspace. */
    private Tenant requireTenant(User user) {
        if (user.getTenant() != null) {
            return user.getTenant();
        }
        Tenant personal = new Tenant();
        String label = user.getFirstname() != null && !user.getFirstname().isBlank()
                ? user.getFirstname().trim() + "'s Workspace"
                : "Personal Workspace";
        personal.setName(label);
        Tenant saved = tenantRepository.save(personal);
        user.setTenant(saved);
        userRepository.save(user);
        return saved;
    }

    /**
     * Deindex in document-mcp, then soft-delete locally. Soft-delete is skipped
     * when MCP tombstone fails so the UI cannot report success while vectors remain searchable.
     * MCP delete is idempotent (already-absent / never-indexed refs succeed).
     */
    private void deindexAndSoftDelete(PolicyDocument doc) {
        pythonIndexClient.deindex(doc.getTenantId(), doc.getExternalId());
        softDeleteLocal(doc);
    }

    private void softDeleteLocal(PolicyDocument doc) {
        doc.setDeletedAt(Instant.now());
        doc.setIndexStatus(IndexStatus.DEINDEXED);
        documentRepository.save(doc);
        try {
            Files.deleteIfExists(uploadRoot.resolve(doc.getStoragePath()));
        } catch (IOException e) {
            log.warn("Failed to delete policy file {} for doc {}: {}",
                    doc.getStoragePath(), doc.getId(), e.getMessage());
        }
    }

    private PolicyDocumentResponse toResponse(PolicyDocument d) {
        return PolicyDocumentResponse.builder()
                .id(d.getId())
                .folderId(d.getFolder().getId())
                .folderName(d.getFolder().getName())
                .filename(d.getFilename())
                .contentType(d.getContentType())
                .sizeBytes(d.getSizeBytes() != null ? d.getSizeBytes() : 0L)
                .indexStatus(d.getIndexStatus())
                .skipReason(d.getSkipReason())
                .lastIndexedAt(d.getLastIndexedAt())
                .createdAt(d.getCreatedAt())
                .build();
    }

    private String sanitizeFilename(String filename) {
        return filename.replaceAll("[^a-zA-Z0-9._\\-]", "_");
    }

    private String sha256(String text) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder();
            for (byte b : hash) hex.append(String.format("%02x", b));
            return hex.toString();
        } catch (Exception e) {
            return String.valueOf(text.hashCode());
        }
    }
}
