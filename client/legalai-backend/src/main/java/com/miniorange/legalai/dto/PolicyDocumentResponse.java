package com.miniorange.legalai.dto;

import com.miniorange.legalai.entity.enums.IndexStatus;
import lombok.Builder;
import lombok.Getter;

import java.time.Instant;

@Getter
@Builder
public class PolicyDocumentResponse {
    private String id;
    private String folderId;
    private String folderName;
    private String filename;
    private String contentType;
    private long sizeBytes;
    private IndexStatus indexStatus;
    private String skipReason;
    private Instant lastIndexedAt;
    private Instant createdAt;
}
