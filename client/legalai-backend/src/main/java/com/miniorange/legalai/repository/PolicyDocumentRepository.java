package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.PolicyDocument;
import com.miniorange.legalai.entity.PolicyFolder;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;

public interface PolicyDocumentRepository extends JpaRepository<PolicyDocument, String> {
    List<PolicyDocument> findAllByFolderAndDeletedAtIsNullOrderByCreatedAtDesc(PolicyFolder folder);
    long countByFolderAndDeletedAtIsNull(PolicyFolder folder);
    // Includes soft-deleted rows — used by the DPDP purge to hard-delete everything.
    List<PolicyDocument> findAllByTenantId(String tenantId);

    @Query("SELECT COALESCE(SUM(p.sizeBytes), 0) FROM PolicyDocument p WHERE p.tenantId = :tenantId AND p.deletedAt IS NULL")
    long sumActiveSizeBytesByTenant(@Param("tenantId") String tenantId);
}
