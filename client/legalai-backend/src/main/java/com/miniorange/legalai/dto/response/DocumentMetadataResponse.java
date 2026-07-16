package com.miniorange.legalai.dto.response;

import com.miniorange.legalai.entity.enums.DocStatus;
import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class DocumentMetadataResponse {
    private String id;
    private String name;
    private long sizeBytes;
    private DocStatus status;
    private Integer pages;
    private String type;
    private DocMetadata metadata;

    @Getter
    @Setter
    public static class DocMetadata {
        private String parties;
        private String effectiveDate;
        private String governingLaw;
        private String term;
        private String liabilityCap;
        private String jurisdiction;
    }
}
