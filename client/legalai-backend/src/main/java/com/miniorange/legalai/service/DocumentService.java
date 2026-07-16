package com.miniorange.legalai.service;

import com.miniorange.legalai.entity.Document;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.AuditAction;
import com.miniorange.legalai.entity.enums.DocStatus;
import com.miniorange.legalai.repository.DocumentRepository;
import com.miniorange.legalai.repository.PolicyDocumentRepository;
import com.miniorange.legalai.util.FileTypeValidator;
import org.apache.tika.Tika;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

@Service
public class DocumentService {

    private final DocumentRepository documentRepository;
    private final PolicyDocumentRepository policyDocumentRepository;
    private final ContractExtractionService contractExtractionService;
    private final AuditService auditService;

    @Value("${app.upload.dir:uploads}")
    private String uploadDir;

    @Value("${app.tenant.storage-quota-mb:5120}")
    private long tenantStorageQuotaMb;

    public DocumentService(DocumentRepository documentRepository,
                           PolicyDocumentRepository policyDocumentRepository,
                           ContractExtractionService contractExtractionService,
                           AuditService auditService) {
        this.documentRepository = documentRepository;
        this.policyDocumentRepository = policyDocumentRepository;
        this.contractExtractionService = contractExtractionService;
        this.auditService = auditService;
    }

    public Document upload(MultipartFile file, User owner) throws IOException {
        if (owner.getTenant() != null) {
            String tenantId = owner.getTenant().getId();
            long current = documentRepository.sumSizeBytesByTenant(tenantId)
                    + policyDocumentRepository.sumActiveSizeBytesByTenant(tenantId);
            long quotaBytes = tenantStorageQuotaMb * 1024 * 1024;
            if (current + file.getSize() > quotaBytes) {
                throw new IllegalArgumentException(
                        "Tenant storage quota exceeded (" + tenantStorageQuotaMb + " MB limit)");
            }
        }

        // Sniff the actual bytes BEFORE writing anything to disk or creating a DB
        // row — the client-supplied Content-Type header is trivially spoofable and
        // this path previously had NO type restriction at all.
        byte[] bytes = file.getBytes();
        String detectedType = FileTypeValidator.detectAllowedType(bytes);
        if (detectedType == null) {
            throw new IllegalArgumentException(
                    "File type not supported (detected: " + new Tika().detect(bytes) + ")");
        }

        Document doc = new Document();
        doc.setName(file.getOriginalFilename());
        doc.setSizeBytes(file.getSize());
        doc.setContentType(detectedType);
        doc.setOwner(owner);
        doc.setStatus(DocStatus.PROCESSING);
        doc = documentRepository.save(doc);

        Path dir = Paths.get(uploadDir, doc.getId());
        Files.createDirectories(dir);
        Path dest = dir.resolve(file.getOriginalFilename());
        Files.write(dest, bytes);

        doc.setFilePath(dest.toString());
        doc = documentRepository.save(doc);

        auditService.log(owner, AuditAction.DOCUMENT_UPLOAD, "contract", doc.getId(), doc.getName());

        // Async extraction — status flips to READY when complete
        contractExtractionService.extractAsync(doc, bytes,
                detectedType,
                file.getOriginalFilename() != null ? file.getOriginalFilename() : doc.getId());

        return doc;
    }

    public Document getByIdAndOwner(String id, User owner) {
        return documentRepository.findByIdAndOwner(id, owner)
                .orElseThrow(() -> new RuntimeException("Document not found: " + id));
    }

    public void delete(String id, User owner) {
        Document doc = getByIdAndOwner(id, owner);
        String name = doc.getName();
        documentRepository.delete(doc);
        auditService.log(owner, AuditAction.DOCUMENT_DELETE, "contract", id, name);
    }
}
