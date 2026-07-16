package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.ConnectorRegistration;
import com.miniorange.legalai.entity.SyncJob;
import com.miniorange.legalai.entity.enums.SyncStatus;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface SyncJobRepository extends JpaRepository<SyncJob, String> {

    Page<SyncJob> findAllByRegistrationOrderByCreatedAtDesc(ConnectorRegistration registration, Pageable pageable);

    void deleteAllByRegistration(ConnectorRegistration registration);

    long countByStatusIn(List<SyncStatus> statuses);

    boolean existsByRegistrationAndStatusIn(ConnectorRegistration registration, List<SyncStatus> statuses);
}
