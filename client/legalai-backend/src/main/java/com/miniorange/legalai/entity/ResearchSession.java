package com.miniorange.legalai.entity;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

@Entity
@Table(name = "research_sessions")
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class ResearchSession {

    @Id
    private String id = UUID.randomUUID().toString();

    @ManyToOne(optional = false, fetch = FetchType.LAZY)
    @JoinColumn(name = "user_id")
    private User user;

    @Column(name = "tenant_id")
    private String tenantId;

    @Column(name = "matter_id")
    private String matterId;

    @Column(name = "project_id")
    private String projectId;

    @Column(nullable = false)
    private String title = "New research";

    @Column(nullable = false)
    private String mode = "research";

    @Column(name = "deep_research")
    private boolean deepResearch = false;

    @OneToMany(mappedBy = "session", cascade = CascadeType.ALL, orphanRemoval = true, fetch = FetchType.LAZY)
    @OrderBy("createdAt ASC")
    private List<ResearchMessage> messages = new ArrayList<>();

    /** Unique token for read-only public share links. Null if not shared. */
    @Column(unique = true)
    private String shareToken;

    /** Pinned chats sort to the top of the sidebar list. */
    @Column(nullable = false)
    private boolean pinned = false;

    /** Archived chats are hidden from the default list but not deleted. */
    @Column(nullable = false)
    private boolean archived = false;

    @CreatedDate
    @Column(updatable = false)
    private LocalDateTime createdAt;
}
