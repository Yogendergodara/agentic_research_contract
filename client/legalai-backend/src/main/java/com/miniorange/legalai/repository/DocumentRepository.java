package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.Document;
import com.miniorange.legalai.entity.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.util.List;
import java.util.Optional;

public interface DocumentRepository extends JpaRepository<Document, String> {
    List<Document> findAllByOwner(User owner);
    Optional<Document> findByIdAndOwner(String id, User owner);

    @Query("SELECT COALESCE(SUM(d.sizeBytes), 0) FROM Document d WHERE d.owner.tenant.id = :tenantId")
    long sumSizeBytesByTenant(@Param("tenantId") String tenantId);
}
