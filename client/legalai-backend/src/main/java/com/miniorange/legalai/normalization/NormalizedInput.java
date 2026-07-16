package com.miniorange.legalai.normalization;

import lombok.Builder;
import lombok.Getter;

import java.util.Map;

/**
 * One unit of input after normalization — ready to be included in NormalizedPayload.
 * Python receives this and can act on extractedText directly without parsing files.
 */
@Getter
@Builder
public class NormalizedInput {

    public enum Type { TEXT, DOCUMENT, IMAGE, URL }

    private final Type type;

    /** Extracted plain text. Null for images (Python handles vision). */
    private final String extractedText;

    /** Internal storage path — Python can fetch the raw file if needed. */
    private final String storageKey;

    /** Public URL for the stored file. */
    private final String storageUrl;

    /** Original MIME type of the uploaded file. */
    private final String mimeType;

    /** Original file name or source URL. */
    private final String sourceName;

    /** Extra metadata: pageCount, wordCount, scrapeTimestamp, etc. */
    private final Map<String, Object> metadata;
}
