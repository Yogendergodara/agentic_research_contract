package com.miniorange.legalai.dto.response;

import com.miniorange.legalai.entity.enums.DocStatus;
import lombok.AllArgsConstructor;
import lombok.Getter;

@Getter
@AllArgsConstructor
public class DocumentStatusResponse {
    private DocStatus status;
    private Integer progress;
}
