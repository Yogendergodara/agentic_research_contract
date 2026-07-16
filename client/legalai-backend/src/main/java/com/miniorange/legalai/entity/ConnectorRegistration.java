package com.miniorange.legalai.entity;

import com.miniorange.legalai.entity.enums.ConnectorType;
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
@Table(name = "connector_registrations")
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class ConnectorRegistration {

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "tenant_id", nullable = false)
    private Tenant tenant;

    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "owner_id", nullable = false)
    private User owner;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private ConnectorType type;

    @Column(nullable = false)
    private String name;

    // ACTIVE | DISCONNECTED | ERROR
    @Column(nullable = false)
    private String status = "ACTIVE";

    @Column(nullable = false)
    private Float authorityScore = 0.5f;

    @Column(nullable = false)
    private Integer syncIntervalMinutes = 1440;

    private Instant lastSyncedAt;
    private Instant nextSyncAt;

    // Opaque delta cursor (Graph @odata.deltaLink, Drive pageToken, Confluence cursor)
    @Column(columnDefinition = "TEXT")
    private String deltaToken;

    private String webhookId;
    private String webhookSecret;

    // DMS only; null for SaaS connectors
    private String baseUrl;

    // Atlassian workspace base URL (e.g. https://mycompany.atlassian.net) — populated at OAuth time
    private String workspaceUrl;

    // Typed JSON per ConnectorType (serialized by ConnectorRegistrationService)
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "jsonb")
    private String scopeConfigJson;

    @Column(nullable = false)
    private Integer maxFileSizeMb = 50;

    @Column(nullable = false)
    private Integer syncBatchSize = 50;

    @Column(nullable = false)
    private Integer syncBatchDelayMs = 200;

    @CreatedDate
    @Column(updatable = false)
    private LocalDateTime createdAt;

    @LastModifiedDate
    private LocalDateTime updatedAt;
}
