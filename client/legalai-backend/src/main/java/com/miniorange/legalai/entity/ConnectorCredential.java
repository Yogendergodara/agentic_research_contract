package com.miniorange.legalai.entity;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.springframework.data.annotation.LastModifiedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.LocalDateTime;

@Entity
@Table(name = "connector_credentials")
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class ConnectorCredential {

    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;

    @OneToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "registration_id", nullable = false, unique = true)
    private ConnectorRegistration registration;

    // AES-GCM encrypted JSON: {accessToken, refreshToken, expiresAt, scopes[]}
    @Column(columnDefinition = "TEXT", nullable = false)
    private String encryptedPayload;

    @LastModifiedDate
    private LocalDateTime updatedAt;
}
