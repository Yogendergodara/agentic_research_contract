package com.miniorange.legalai.controller;

import com.miniorange.legalai.dto.AuditLogResponse;
import com.miniorange.legalai.entity.AuditLog;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.AuditAction;
import com.miniorange.legalai.repository.AuditLogRepository;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.data.jpa.domain.Specification;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;

@RestController
@RequestMapping("/audit")
public class AuditController {

    private final AuditLogRepository auditLogRepository;

    public AuditController(AuditLogRepository auditLogRepository) {
        this.auditLogRepository = auditLogRepository;
    }

    @GetMapping("/logs")
    public ResponseEntity<Page<AuditLogResponse>> getLogs(
            Authentication auth,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "50") int size,
            @RequestParam(required = false) String action,
            @RequestParam(required = false) String from,
            @RequestParam(required = false) String to
    ) {
        User user = (User) auth.getPrincipal();
        String tenantId = user.getTenant() != null ? user.getTenant().getId() : null;

        AuditAction actionFilter = null;
        if (action != null && !action.isBlank()) {
            try { actionFilter = AuditAction.valueOf(action.toUpperCase()); } catch (IllegalArgumentException ignored) {}
        }
        Instant fromInstant = from != null && !from.isBlank() ? Instant.parse(from) : null;
        Instant toInstant   = to   != null && !to.isBlank()   ? Instant.parse(to)   : null;

        final AuditAction finalAction = actionFilter;
        final String finalTenantId = tenantId;
        final Instant finalFrom = fromInstant;
        final Instant finalTo = toInstant;

        Specification<AuditLog> spec = Specification.where(
                (root, q, cb) -> finalTenantId != null
                        ? cb.equal(root.get("tenantId"), finalTenantId)
                        : cb.conjunction()
        );
        if (finalAction != null) {
            spec = spec.and((root, q, cb) -> cb.equal(root.get("action"), finalAction));
        }
        if (finalFrom != null) {
            spec = spec.and((root, q, cb) -> cb.greaterThanOrEqualTo(root.get("createdAt"), finalFrom));
        }
        if (finalTo != null) {
            spec = spec.and((root, q, cb) -> cb.lessThanOrEqualTo(root.get("createdAt"), finalTo));
        }

        PageRequest pageable = PageRequest.of(page, Math.min(size, 200),
                Sort.by(Sort.Direction.DESC, "createdAt"));
        Page<AuditLogResponse> result = auditLogRepository.findAll(spec, pageable)
                .map(AuditLogResponse::from);

        return ResponseEntity.ok(result);
    }
}
