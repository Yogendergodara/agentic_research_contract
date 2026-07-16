package com.miniorange.legalai.entity;

import jakarta.persistence.*;
import lombok.Getter;
import lombok.Setter;
import org.springframework.data.annotation.CreatedDate;
import org.springframework.data.jpa.domain.support.AuditingEntityListener;

import java.time.LocalDateTime;

@Entity
@Table(
    name = "user_tenant_roles",
    uniqueConstraints = @UniqueConstraint(columnNames = {"user_id", "tenant_id", "role_id"})
)
@EntityListeners(AuditingEntityListener.class)
@Getter
@Setter
public class UserTenantRole {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(optional = false)
    @JoinColumn(name = "user_id")
    private User user;

    @ManyToOne(optional = false)
    @JoinColumn(name = "tenant_id")
    private Tenant tenant;

    @ManyToOne(optional = false)
    @JoinColumn(name = "role_id")
    private Role role;

    @CreatedDate
    @Column(updatable = false)
    private LocalDateTime createdAt;
}
