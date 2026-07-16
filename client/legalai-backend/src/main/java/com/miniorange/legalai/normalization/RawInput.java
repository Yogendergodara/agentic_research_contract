package com.miniorange.legalai.normalization;

import lombok.Builder;
import lombok.Getter;
import org.springframework.web.multipart.MultipartFile;

/**
 * One unit of raw user input before normalization.
 * Created by ChatController before dispatching to NormalizationService.
 */
@Getter
@Builder
public class RawInput {

    public enum Type { TEXT, DOCUMENT, IMAGE, URL }

    private final Type type;

    /** For TEXT inputs — the raw query or pasted content. */
    private final String text;

    /** For DOCUMENT and IMAGE inputs — the uploaded file. */
    private final MultipartFile file;

    /** For URL inputs — the link to scrape. */
    private final String url;

    /** Storage key returned after the file is persisted (set after storage). */
    private final String storageKey;
}
