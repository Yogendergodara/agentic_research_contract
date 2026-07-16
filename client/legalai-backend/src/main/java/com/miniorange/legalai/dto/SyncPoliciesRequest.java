package com.miniorange.legalai.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.Builder;
import lombok.Getter;

import java.util.List;

/**
 * Request body for POST /tools/sync_policies on the Python AI service.
 * Sends a full tenant batch in one call.
 */
@Getter
@Builder
public class SyncPoliciesRequest {

    @JsonProperty("tenant_id")
    private final String tenantId;

    @JsonProperty("policies")
    private final List<PolicyDoc> policies;

    /**
     * false  = upsert (add / update individual docs)
     * true   = wipe all existing policies for this tenant and replace with this batch
     */
    @JsonProperty("replace_policies")
    private final boolean replacePolicies;

    @JsonProperty("source")
    private final String source;

    @Getter
    @Builder
    public static class PolicyDoc {

        @JsonProperty("document_id")
        private final String documentId;

        @JsonProperty("title")
        private final String title;

        @JsonProperty("text")
        private final String text;
    }
}
