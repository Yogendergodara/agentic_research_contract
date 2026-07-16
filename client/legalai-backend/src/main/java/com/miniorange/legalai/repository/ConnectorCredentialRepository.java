package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.ConnectorCredential;
import com.miniorange.legalai.entity.ConnectorRegistration;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

public interface ConnectorCredentialRepository extends JpaRepository<ConnectorCredential, String> {
    Optional<ConnectorCredential> findByRegistration(ConnectorRegistration registration);

    void deleteByRegistration(ConnectorRegistration registration);
}
