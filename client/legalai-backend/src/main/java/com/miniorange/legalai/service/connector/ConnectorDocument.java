package com.miniorange.legalai.service.connector;

import lombok.Builder;
import lombok.Getter;

import java.time.Instant;

/**
 * Normalized representation of a document returned by any connector adapter.
 */
@Getter
@Builder
public class ConnectorDocument {
    private final String externalId;
    private final String externalEtag;      // ETag/version from source for Gate 1 skip
    private final String url;
    private final String title;
    private final String contentType;
    private final long sizeBytes;
    private final Instant lastModified;
    private final String aclJson;           // {"users":["a@b.com"], "groups":["HR"]}
    private final byte[] content;           // null if deleted = true
    private final boolean deleted;          // true when document was removed from source
}
