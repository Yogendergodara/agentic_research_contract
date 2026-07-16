package com.miniorange.legalai.dto;

import lombok.Builder;
import lombok.Getter;

import java.time.Instant;

@Getter
@Builder
public class PolicyFolderResponse {
    private String id;
    private String name;
    private long documentCount;
    private Instant createdAt;
}
