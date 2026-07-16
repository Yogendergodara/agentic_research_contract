package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.UserTenantRole;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface UserTenantRoleRepository extends JpaRepository<UserTenantRole, Long> {
    List<UserTenantRole> findAllByTenant(Tenant tenant);
    List<UserTenantRole> findAllByUser(User user);
    Optional<UserTenantRole> findByUserAndTenant(User user, Tenant tenant);
    boolean existsByUserAndTenant(User user, Tenant tenant);
}
