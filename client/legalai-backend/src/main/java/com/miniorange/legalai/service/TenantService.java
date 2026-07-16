package com.miniorange.legalai.service;

import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.exception.TenantNotFoundException;
import com.miniorange.legalai.repository.TenantRepository;
import org.springframework.stereotype.Service;

@Service
public class TenantService {

    private final TenantRepository tenantRepository;

    public TenantService(TenantRepository tenantRepository) {
        this.tenantRepository = tenantRepository;
    }

    public Tenant getTenantById(String id) {
        return tenantRepository.findById(id)
                .orElseThrow(() -> new TenantNotFoundException("Tenant not found with id: " + id));
    }

    public Tenant createTenant(Tenant tenant) {
        return tenantRepository.save(tenant);
    }

    public void deleteTenant(String id) {
        getTenantById(id);
        tenantRepository.deleteById(id);
    }
}
