package com.miniorange.legalai.dto.response;

import com.miniorange.legalai.entity.enums.DocStatus;
import lombok.AllArgsConstructor;
import lombok.Getter;

@Getter
@AllArgsConstructor
public class DocumentUploadResponse {
    private String documentId;
    private DocStatus status;
    private String name;
    private long sizeBytes;
}
