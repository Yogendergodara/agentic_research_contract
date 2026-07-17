package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.ResearchSession;
import com.miniorange.legalai.entity.User;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface ResearchSessionRepository extends JpaRepository<ResearchSession, String> {

    Page<ResearchSession> findAllByUserOrderByCreatedAtDesc(User user, Pageable pageable);

    Page<ResearchSession> findAllByUserAndArchivedOrderByPinnedDescCreatedAtDesc(User user, boolean archived, Pageable pageable);

    Page<ResearchSession> findAllByTenantIdOrderByCreatedAtDesc(String tenantId, Pageable pageable);

    Optional<ResearchSession> findByIdAndUser(String id, User user);

    List<ResearchSession> findAllByUser(User user);

    Optional<ResearchSession> findByShareToken(String shareToken);
}
