package com.miniorange.legalai.dto;

import lombok.Builder;
import lombok.Getter;

@Getter
@Builder
public class IndexRequest {
    /** Must be a UUID string — document-mcp uses it as both document_id and policy_ref. */
    private final String docId;
    private final String tenantId;
    private final String title;
    private final String text;
}
