package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.Tenant;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

public interface ConnectorRegistrationRepository extends JpaRepository<ConnectorRegistration, String> {

    List<ConnectorRegistration> findAllByTenant(Tenant tenant);

    List<ConnectorRegistration> findAllByTenantAndStatus(Tenant tenant, String status);

    Optional<ConnectorRegistration> findByIdAndTenant(String id, Tenant tenant);

    // Used by the scheduler to find sources due for sync
    @Query("SELECT r FROM ConnectorRegistration r WHERE r.status = 'ACTIVE' AND (r.nextSyncAt IS NULL OR r.nextSyncAt <= :now)")
    List<ConnectorRegistration> findDueForSync(@Param("now") Instant now);

    List<String> findIdsByTenantAndStatus(Tenant tenant, String status);
}
