package com.miniorange.legalai.dto.request;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class ContractReviewRequest {
    private String documentId;
    private String jurisdiction;
}
