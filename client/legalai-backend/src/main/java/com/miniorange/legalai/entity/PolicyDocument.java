package com.miniorange.legalai.entity;

import com.miniorange.legalai.entity.enums.IndexStatus;
import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.Instant;

@Entity
@Table(name = "policy_document")
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class PolicyDocument {

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "folder_id", nullable = false)
    private PolicyFolder folder;

    @Column(nullable = false)
    private String tenantId;

    @Column(nullable = false, unique = true)
    private String externalId;

    @Column(nullable = false)
    private String filename;

    @Column(nullable = false)
    private String storagePath;

    private String contentType;

    private Long sizeBytes;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private IndexStatus indexStatus = IndexStatus.PENDING;

    private String contentHash;

    private String skipReason;

    private Instant lastIndexedAt;

    private Instant deletedAt;

    @CreatedDate
    private Instant createdAt;
}
