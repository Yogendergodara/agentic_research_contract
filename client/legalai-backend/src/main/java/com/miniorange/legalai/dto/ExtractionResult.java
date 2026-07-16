package com.miniorange.legalai.dto;

import lombok.Builder;
import lombok.Getter;

@Getter
@Builder
public class ExtractionResult {
    private final String text;
    private final int pageCount;
    private final int wordCount;
    private final String author;
    private final String title;
    private final boolean success;
    private final String errorMessage;
}
