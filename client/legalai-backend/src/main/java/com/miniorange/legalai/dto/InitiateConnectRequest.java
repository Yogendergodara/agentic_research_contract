package com.miniorange.legalai.dto;

import com.miniorange.legalai.entity.enums.ConnectorType;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Getter
@Setter
@NoArgsConstructor
public class InitiateConnectRequest {
    private ConnectorType type;
    private String name;
    private String baseUrl;        // DMS only
    private String scopeConfigJson; // JSON string per connector type
    private Integer maxFileSizeMb;
}
