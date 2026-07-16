package com.miniorange.legalai.dto.response;

import com.miniorange.legalai.entity.enums.TenantPlan;
import com.miniorange.legalai.entity.enums.TenantStatus;
import lombok.Getter;
import lombok.Setter;

import java.time.LocalDateTime;

@Getter
@Setter
public class TenantResponse {
    private String id;
    private String name;
    private TenantPlan plan;
    private TenantStatus status;
    private Integer maxUsers;
    private LocalDateTime createdAt;
}
