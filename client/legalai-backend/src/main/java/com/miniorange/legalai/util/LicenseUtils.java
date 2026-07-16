package com.miniorange.legalai.util;

import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.TenantPlan;
import com.miniorange.legalai.entity.enums.UserLicense;

/**
 * Resolves the effective license for a user.
 * Tenant members: license is NULL in users table — derived from tenant.plan.
 * Solo users: license comes from their own users.license column.
 */
public final class LicenseUtils {

    private LicenseUtils() {}

    /**
     * Returns the effective license string ("free", "pro", "enterprise", "enterprise_custom").
     */
    public static String resolve(User user) {
        if (user.getTenant() != null && user.getLicense() == null) {
            return fromTenantPlan(user.getTenant().getPlan());
        }
        return user.getLicense() != null ? user.getLicense().name().toLowerCase() : "free";
    }

    /**
     * Returns the effective UserLicense enum value for permission checks.
     * Returns null for solo users with no license set (treated as FREE).
     */
    public static UserLicense resolveEnum(User user) {
        if (user.getTenant() != null && user.getLicense() == null) {
            return user.getTenant().getPlan() == TenantPlan.ENTERPRISE
                    ? UserLicense.ENTERPRISE_CUSTOM
                    : UserLicense.ENTERPRISE;
        }
        return user.getLicense();
    }

    private static String fromTenantPlan(TenantPlan plan) {
        return switch (plan) {
            case ENTERPRISE -> "enterprise_custom";
            default         -> "enterprise";       // PROFESSIONAL
        };
    }
}
