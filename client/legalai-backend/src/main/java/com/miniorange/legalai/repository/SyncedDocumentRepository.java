package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.SyncedDocument;
import com.miniorange.legalai.entity.enums.IndexStatus;
import com.miniorange.legalai.entity.enums.IndexPriority;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface SyncedDocumentRepository extends JpaRepository<SyncedDocument, String> {

    Optional<SyncedDocument> findByRegistrationAndExternalId(ConnectorRegistration registration, String externalId);

    void deleteAllByRegistration(ConnectorRegistration registration);

    // Includes soft-deleted rows — used by the DPDP purge to deindex + hard-delete everything.
    List<SyncedDocument> findAllByRegistration(ConnectorRegistration registration);

    Page<SyncedDocument> findAllByRegistrationAndDeletedAtIsNull(ConnectorRegistration registration, Pageable pageable);

    Page<SyncedDocument> findAllByRegistrationAndIndexStatusAndDeletedAtIsNull(
            ConnectorRegistration registration, IndexStatus status, Pageable pageable);

    Page<SyncedDocument> findAllByRegistrationAndPriorityAndDeletedAtIsNull(
            ConnectorRegistration registration, IndexPriority priority, Pageable pageable);

    // Tenant-scoped duplicate detection — never cross tenant boundaries
    @Query("SELECT d FROM SyncedDocument d WHERE d.tenantId = :tenantId AND d.contentHash = :hash AND d.deletedAt IS NULL")
    Optional<SyncedDocument> findFirstByTenantIdAndContentHash(
            @Param("tenantId") String tenantId, @Param("hash") String hash);

    // Count active documents per registration for status summaries
    @Query("SELECT COUNT(d) FROM SyncedDocument d WHERE d.registration = :reg AND d.deletedAt IS NULL AND d.indexStatus = :status")
    long countByRegistrationAndIndexStatus(
            @Param("reg") ConnectorRegistration registration, @Param("status") IndexStatus status);

    // Find documents to soft-delete: previously seen but no longer returned by source
    @Query("SELECT d FROM SyncedDocument d WHERE d.registration = :reg AND d.externalId NOT IN :activeIds AND d.deletedAt IS NULL")
    List<SyncedDocument> findByRegistrationAndExternalIdNotIn(
            @Param("reg") ConnectorRegistration registration, @Param("activeIds") List<String> activeIds);
}
