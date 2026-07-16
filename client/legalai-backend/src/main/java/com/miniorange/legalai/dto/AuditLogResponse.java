package com.miniorange.legalai.dto;

import com.miniorange.legalai.entity.AuditLog;
import lombok.Builder;
import lombok.Getter;

import java.time.Instant;

@Getter
@Builder
public class AuditLogResponse {

    private String id;
    private String tenantId;
    private Long userId;
    private String userEmail;
    private String userDisplayName;
    private String action;
    private String resourceType;
    private String resourceId;
    private String resourceName;
    private String detail;
    private Instant createdAt;

    public static AuditLogResponse from(AuditLog log) {
        return AuditLogResponse.builder()
                .id(log.getId())
                .tenantId(log.getTenantId())
                .userId(log.getUserId())
                .userEmail(log.getUserEmail())
                .userDisplayName(log.getUserDisplayName())
                .action(log.getAction() != null ? log.getAction().name() : null)
                .resourceType(log.getResourceType())
                .resourceId(log.getResourceId())
                .resourceName(log.getResourceName())
                .detail(log.getDetail())
                .createdAt(log.getCreatedAt())
                .build();
    }
}
