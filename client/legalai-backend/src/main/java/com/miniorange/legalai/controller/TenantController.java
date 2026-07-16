package com.miniorange.legalai.controller;

import com.miniorange.legalai.dto.request.TenantRequest;
import com.miniorange.legalai.dto.response.TenantResponse;
import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.service.TenantDataPurgeService;
import com.miniorange.legalai.service.TenantService;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

@RestController
@RequestMapping("/tenants")
public class TenantController {

    /** Exact phrase required in the request body before a workspace purge runs. */
    public static final String PURGE_CONFIRMATION = "DELETE ALL DATA";

    private final TenantService tenantService;
    private final TenantDataPurgeService purgeService;

    public TenantController(TenantService tenantService, TenantDataPurgeService purgeService) {
        this.tenantService = tenantService;
        this.purgeService = purgeService;
    }

    /**
     * DPDP data-erasure: hard-delete ALL data in the caller's own workspace
     * (policies, contracts, connector data, chat history, matters, projects)
     * including files on disk and the vector index. Audit logs are retained.
     * Requires body {"confirm": "DELETE ALL DATA"} — this is irreversible.
     */
    @DeleteMapping("/data")
    public ResponseEntity<Map<String, Integer>> purgeMyWorkspaceData(
            @RequestBody(required = false) PurgeRequest body,
            @AuthenticationPrincipal User user) {
        if (body == null || !PURGE_CONFIRMATION.equals(body.confirm())) {
            throw new IllegalArgumentException(
                    "Workspace purge requires confirmation: send {\"confirm\": \"" + PURGE_CONFIRMATION + "\"}");
        }
        return ResponseEntity.ok(purgeService.purgeTenantData(user));
    }

    public record PurgeRequest(String confirm) {}

    @GetMapping("/{id}")
    public ResponseEntity<TenantResponse> getTenantById(@PathVariable String id) {
        return ResponseEntity.ok(toResponse(tenantService.getTenantById(id)));
    }

    @PostMapping
    public ResponseEntity<TenantResponse> createTenant(@RequestBody TenantRequest request) {
        Tenant tenant = new Tenant();
        tenant.setName(request.getName());
        return ResponseEntity.status(201).body(toResponse(tenantService.createTenant(tenant)));
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> deleteTenant(@PathVariable String id) {
        tenantService.deleteTenant(id);
        return ResponseEntity.noContent().build();
    }

    private TenantResponse toResponse(Tenant tenant) {
        TenantResponse response = new TenantResponse();
        response.setId(tenant.getId());
        response.setName(tenant.getName());
        response.setPlan(tenant.getPlan());
        response.setStatus(tenant.getStatus());
        response.setMaxUsers(tenant.getMaxUsers());
        response.setCreatedAt(tenant.getCreatedAt());
        return response;
    }
}
