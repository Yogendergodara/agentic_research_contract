package com.miniorange.legalai.entity;

import com.miniorange.legalai.entity.enums.SyncStatus;
import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.Instant;
import java.time.LocalDateTime;

@Entity
@Table(name = "sync_jobs")
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class SyncJob {

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "registration_id", nullable = false)
    private ConnectorRegistration registration;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private SyncStatus status = SyncStatus.QUEUED;

    @Column(nullable = false)
    private Integer retryCount = 0;

    @Column(nullable = false)
    private Integer maxRetries = 3;

    private Instant startedAt;
    private Instant finishedAt;

    private Integer documentsDiscovered = 0;
    private Integer documentsIndexed = 0;
    private Integer documentsSkipped = 0;
    private Integer documentsDuplicate = 0;
    private Integer documentsDeindexed = 0;

    @Column(columnDefinition = "TEXT")
    private String errorMessage;

    @CreatedDate
    @Column(updatable = false)
    private LocalDateTime createdAt;
}
