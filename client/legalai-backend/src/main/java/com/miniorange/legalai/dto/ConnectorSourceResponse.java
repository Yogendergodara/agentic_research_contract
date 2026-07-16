package com.miniorange.legalai.dto;

import com.miniorange.legalai.entity.enums.ConnectorType;
import lombok.Builder;
import lombok.Getter;

import java.time.Instant;

@Getter
@Builder
public class ConnectorSourceResponse {
    private final String id;
    private final ConnectorType type;
    private final String name;
    private final String status;
    private final Float authorityScore;
    private final Instant lastSyncedAt;
    private final Instant nextSyncAt;

    // Document count summaries
    private final long docsIndexed;
    private final long docsPending;
    private final long docsSkipped;
    private final long docsError;

    // Scope configuration JSON (e.g. selected space keys for Confluence)
    private final String scopeConfigJson;

    // How often this source syncs (minutes). 1440 = daily, 10080 = weekly, 43200 = monthly.
    private final Integer syncIntervalMinutes;
}
