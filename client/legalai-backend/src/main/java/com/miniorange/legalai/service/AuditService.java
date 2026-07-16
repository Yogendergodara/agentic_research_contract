package com.miniorange.legalai.service;

import com.miniorange.legalai.entity.AuditLog;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.AuditAction;
import com.miniorange.legalai.repository.AuditLogRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@Service
public class AuditService {

    private static final Logger log = LoggerFactory.getLogger(AuditService.class);

    private final AuditLogRepository repository;
    private final ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();

    public AuditService(AuditLogRepository repository) {
        this.repository = repository;
    }

    public void log(User actor, AuditAction action, String resourceType,
                    String resourceId, String resourceName) {
        log(actor, action, resourceType, resourceId, resourceName, null);
    }

    public void log(User actor, AuditAction action, String resourceType,
                    String resourceId, String resourceName, String detail) {
        AuditLog entry = buildEntry(actor, action, resourceType, resourceId, resourceName, detail);
        if (TransactionSynchronizationManager.isActualTransactionActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    executor.submit(() -> safeWrite(entry));
                }
            });
        } else {
            executor.submit(() -> safeWrite(entry));
        }
    }

    private AuditLog buildEntry(User actor, AuditAction action, String resourceType,
                                String resourceId, String resourceName, String detail) {
        AuditLog entry = new AuditLog();
        if (actor != null) {
            entry.setTenantId(actor.getTenant() != null ? actor.getTenant().getId() : null);
            entry.setUserId(actor.getId());
            entry.setUserEmail(actor.getEmailId());
            String first = actor.getFirstname() != null ? actor.getFirstname() : "";
            String last  = actor.getLastname()  != null ? actor.getLastname()  : "";
            String display = (first + " " + last).trim();
            entry.setUserDisplayName(display.isBlank() ? actor.getEmailId() : display);
        }
        entry.setAction(action);
        entry.setResourceType(resourceType);
        entry.setResourceId(resourceId);
        entry.setResourceName(resourceName);
        entry.setDetail(detail);
        return entry;
    }

    private void safeWrite(AuditLog entry) {
        try {
            repository.save(entry);
        } catch (Exception e) {
            log.error("Failed to write audit log: {}", e.getMessage());
        }
    }
}
