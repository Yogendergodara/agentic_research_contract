package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.PolicyFolder;
import com.miniorange.legalai.entity.Tenant;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface PolicyFolderRepository extends JpaRepository<PolicyFolder, String> {
    List<PolicyFolder> findAllByTenantOrderByCreatedAtAsc(Tenant tenant);
    Optional<PolicyFolder> findByIdAndTenant(String id, Tenant tenant);
    boolean existsByNameAndTenant(String name, Tenant tenant);
}
