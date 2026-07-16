package com.miniorange.legalai.repository;

import com.miniorange.legalai.entity.ResearchMessage;
import com.miniorange.legalai.entity.ResearchSession;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;

@Repository
public interface ResearchMessageRepository extends JpaRepository<ResearchMessage, String> {

    List<ResearchMessage> findAllBySessionOrderByCreatedAtAsc(ResearchSession session);
}
