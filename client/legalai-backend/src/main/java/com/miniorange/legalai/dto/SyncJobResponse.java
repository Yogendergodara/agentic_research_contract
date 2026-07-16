package com.miniorange.legalai.dto;

import com.miniorange.legalai.entity.enums.SyncStatus;
import lombok.Builder;
import lombok.Getter;

import java.time.Instant;

@Getter
@Builder
public class SyncJobResponse {
    private final String id;
    private final SyncStatus status;
    private final int retryCount;
    private final Instant startedAt;
    private final Instant finishedAt;
    private final int documentsDiscovered;
    private final int documentsIndexed;
    private final int documentsSkipped;
    private final int documentsDuplicate;
    private final int documentsDeindexed;
    private final String errorMessage;
}
