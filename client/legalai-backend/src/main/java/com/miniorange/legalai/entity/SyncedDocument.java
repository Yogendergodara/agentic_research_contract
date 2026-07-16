package com.miniorange.legalai.entity;

import com.miniorange.legalai.entity.enums.IndexPriority;
import com.miniorange.legalai.entity.enums.IndexStatus;
import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.annotation.LastModifiedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.Instant;
import java.time.LocalDateTime;

@Entity
@Table(
    name = "synced_documents",
    uniqueConstraints = {
        @UniqueConstraint(columnNames = {"registration_id", "external_id"})
    },
    indexes = {
        @Index(name = "idx_synced_doc_tenant_hash", columnList = "tenant_id, content_hash")
    }
)
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class SyncedDocument {

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "registration_id", nullable = false)
    private ConnectorRegistration registration;

    // Denormalized for fast tenant-scoped queries without joining through registration
    @Column(name = "tenant_id", nullable = false)
    private String tenantId;

    @Column(name = "external_id", nullable = false)
    private String externalId;

    // Source ETag / version string for Gate 1 skip (avoids download if unchanged)
    private String externalEtag;

    @Column(columnDefinition = "TEXT")
    private String url;

    private String title;
    private String contentType;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private IndexPriority priority = IndexPriority.MEDIUM;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private IndexStatus indexStatus = IndexStatus.PENDING;

    private Float authorityScore;

    // {"users":["a@b.com"], "groups":["HR Team"]}; GIN index created via migration if needed
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "jsonb")
    private String aclJson;

    // SHA-256 of extracted text; unique per tenantId (enforced via idx above)
    @Column(name = "content_hash")
    private String contentHash;

    // Non-null = this is a tenant-scoped duplicate of another document
    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "canonical_doc_id")
    private SyncedDocument canonicalDoc;

    // "file_too_large" | "unsupported_type" | "scope_excluded"
    private String skipReason;

    private Instant lastModifiedExternal;
    private Instant lastIndexedAt;

    // Soft delete; null = active
    private Instant deletedAt;

    @CreatedDate
    @Column(updatable = false)
    private LocalDateTime createdAt;

    @LastModifiedDate
    private LocalDateTime updatedAt;
}
