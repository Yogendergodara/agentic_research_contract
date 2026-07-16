package com.miniorange.legalai.entity;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.LocalDateTime;
import java.util.UUID;

@Entity
@Table(name = "research_messages")
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class ResearchMessage {

    @Id
    private String id = UUID.randomUUID().toString();

    @ManyToOne(optional = false, fetch = FetchType.LAZY)
    @JoinColumn(name = "session_id")
    private ResearchSession session;

    @Column(nullable = false)
    private String role; // "user" | "assistant"

    @Column(nullable = false, columnDefinition = "TEXT")
    private String content;

    /** JSON array of citation objects — stored as text, parsed by client. */
    @Column(columnDefinition = "TEXT")
    private String citations;

    @Column(name = "token_count")
    private Integer tokenCount;

    /** User feedback: +1 thumbs-up, -1 thumbs-down, null = no feedback. */
    @Column
    private Integer rating;

    @CreatedDate
    @Column(updatable = false)
    private LocalDateTime createdAt;
}
