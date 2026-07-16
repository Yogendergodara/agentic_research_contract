package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;
import java.util.Optional;

@Repository
public interface UserRepository extends JpaRepository<User, Long> {
    Optional<User> findByEmailId(String emailId);
    List<User> findAllByTenant(Tenant tenant);
    boolean existsByEmailId(String emailId);
}
