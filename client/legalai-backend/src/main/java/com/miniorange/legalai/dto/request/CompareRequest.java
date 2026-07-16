package com.miniorange.legalai.dto.request;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class CompareRequest {
    private String documentIdA;
    private String documentIdB;
}
