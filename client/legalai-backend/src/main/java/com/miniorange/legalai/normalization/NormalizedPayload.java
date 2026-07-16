package com.miniorange.legalai.normalization;

import lombok.Builder;
import lombok.Getter;

import java.util.List;
import java.util.Map;

/**
 * The complete, normalized request sent to the Python AI service.
 * This is the contract between the Java gateway and the Python AI team.
 */
@Getter
@Builder
public class NormalizedPayload {

    private final String requestId;
    private final SessionContext session;
    private final AuthContext auth;
    private final List<NormalizedInput> inputs;
    private final List<HistoryMessage> history;

    // IDs of ACTIVE connector sources for this tenant — Python uses these to scope retrieval
    private final List<String> connectedSourceIds;

    // User identity for ACL-aware vector search: {"email": "u@co.com", "groups": ["Legal"]}
    private final Map<String, Object> userAcl;

    @Getter
    @Builder
    public static class SessionContext {
        private final String sessionId;
        private final String matterId;
        private final String projectId;
        private final String mode;      // research | draft | review | deep
        private final boolean deep;
    }

    @Getter
    @Builder
    public static class AuthContext {
        private final String userId;
        private final String tenantId;  // null for individual users
        private final String license;   // free | pro | business | enterprise
        private final String role;
        private final List<String> permissions;
    }

    @Getter
    @Builder
    public static class HistoryMessage {
        private final String role;      // user | assistant
        private final String content;
    }
}
