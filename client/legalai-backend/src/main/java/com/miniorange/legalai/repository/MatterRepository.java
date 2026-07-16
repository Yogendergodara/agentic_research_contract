package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.Matter;
import com.miniorange.legalai.entity.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface MatterRepository extends JpaRepository<Matter, String> {

    List<Matter> findAllByUserOrderByCreatedAtDesc(User user);

    List<Matter> findAllByTenantIdOrderByCreatedAtDesc(String tenantId);

    Optional<Matter> findByIdAndUser(String id, User user);
}
