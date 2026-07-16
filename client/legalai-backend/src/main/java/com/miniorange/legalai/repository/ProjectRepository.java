package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.Project;
import com.miniorange.legalai.entity.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface ProjectRepository extends JpaRepository<Project, String> {

    List<Project> findAllByUserOrderByCreatedAtDesc(User user);

    List<Project> findAllByTenantIdOrderByCreatedAtDesc(String tenantId);

    Optional<Project> findByIdAndUser(String id, User user);
}
