package com.miniorange.legalai.security;

import com.miniorange.legalai.entity.enums.UserLicense;

import java.util.List;

/**
 * Maps a UserLicense to the list of feature permissions sent to the Python AI service.
 * Mirrors the permission matrix in the frontend rbac.tsx — keep them in sync.
 */
public final class PermissionResolver {

    private PermissionResolver() {}

    public static List<String> forLicense(UserLicense license) {
        if (license == null) return FREE_PERMISSIONS;
        return switch (license) {
            case FREE              -> FREE_PERMISSIONS;
            case PRO               -> PRO_PERMISSIONS;
            case ENTERPRISE        -> ENTERPRISE_PERMISSIONS;
            case ENTERPRISE_CUSTOM -> ENTERPRISE_CUSTOM_PERMISSIONS;
        };
    }

    // Keep in sync with frontend rbac.tsx — review agent needs contracts/uploads/knowledge on Free.
    private static final List<String> FREE_PERMISSIONS = List.of(
            "research", "judgments", "citations",
            "contracts", "uploads", "knowledge"
    );

    private static final List<String> PRO_PERMISSIONS = List.of(
            "research", "drafting", "contracts", "judgments", "citations",
            "deepResearch", "uploads", "knowledge", "matters",
            "projects", "regulatory", "analytics"
    );

    private static final List<String> ENTERPRISE_PERMISSIONS = List.of(
            "research", "drafting", "contracts", "judgments", "citations",
            "deepResearch", "uploads", "knowledge", "matters",
            "projects", "regulatory", "analytics",
            "agents", "workflows", "users", "billing", "integrations", "aiConfig"
    );

    private static final List<String> ENTERPRISE_CUSTOM_PERMISSIONS = List.of(
            "research", "drafting", "contracts", "judgments", "citations",
            "deepResearch", "uploads", "knowledge", "matters",
            "projects", "regulatory", "analytics",
            "agents", "workflows", "users", "billing", "integrations",
            "aiConfig", "modelMgmt", "tenantMgmt", "sso"
    );
}
