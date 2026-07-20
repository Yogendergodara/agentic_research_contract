package com.miniorange.legalai.service;

import com.miniorange.legalai.entity.ResearchMessage;
import com.miniorange.legalai.entity.ResearchSession;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.repository.ResearchMessageRepository;
import com.miniorange.legalai.repository.ResearchSessionRepository;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

@Service
public class SessionService {

    private final ResearchSessionRepository sessionRepo;
    private final ResearchMessageRepository messageRepo;

    public SessionService(ResearchSessionRepository sessionRepo,
                          ResearchMessageRepository messageRepo) {
        this.sessionRepo = sessionRepo;
        this.messageRepo = messageRepo;
    }

    /** Create a new session; title defaults to first 80 chars of the query. */
    @Transactional
    public ResearchSession createSession(User user, String query, String mode,
                                         boolean deep, String matterId, String projectId) {
        ResearchSession session = new ResearchSession();
        session.setUser(user);
        session.setTenantId(user.getTenant() != null ? user.getTenant().getId() : null);
        session.setTitle(query.length() > 80 ? query.substring(0, 80) + "…" : query);
        session.setMode(mode != null ? mode : "research");
        session.setDeepResearch(deep);
        session.setMatterId(matterId);
        session.setProjectId(projectId);
        return sessionRepo.save(session);
    }

    /**
     * Find an existing session by the client-provided ID, or create one with that exact ID.
     * The frontend generates the UUID up-front and owns the session identity.
     */
    @Transactional
    public ResearchSession findOrCreate(String sessionId, User user, String query, String mode,
                                        boolean deep, String matterId, String projectId) {
        return sessionRepo.findByIdAndUser(sessionId, user).orElseGet(() -> {
            ResearchSession session = new ResearchSession();
            session.setId(sessionId);
            session.setUser(user);
            session.setTenantId(user.getTenant() != null ? user.getTenant().getId() : null);
            session.setTitle(query.length() > 80 ? query.substring(0, 80) + "…" : query);
            session.setMode(mode != null ? mode : "research");
            session.setDeepResearch(deep);
            session.setMatterId(matterId);
            session.setProjectId(projectId);
            return sessionRepo.save(session);
        });
    }

    /** Append user turn then assistant turn to an existing session. */
    @Transactional
    public void appendMessages(String sessionId, String userContent, String assistantContent) {
        appendMessages(sessionId, userContent, assistantContent, null);
    }

    /**
     * Append user turn then assistant turn, storing artifacts JSON in the assistant message's
     * citations field so the React frontend can render source panels from history.
     *
     * @param artifactsJson raw artifacts JSON string from the Python AI stream (may be null/blank)
     */
    @Transactional
    public void appendMessages(String sessionId, String userContent, String assistantContent,
                                String artifactsJson) {
        appendUserMessage(sessionId, userContent);
        appendAssistantMessage(sessionId, assistantContent, artifactsJson);
    }

    /**
     * Persist the user turn immediately when a stream is accepted so attachment
     * markers survive refresh even if the AI stream later fails/times out.
     */
    @Transactional
    public ResearchMessage appendUserMessage(String sessionId, String userContent) {
        ResearchSession session = sessionRepo.findById(sessionId)
                .orElseThrow(() -> new RuntimeException("Session not found: " + sessionId));
        ResearchMessage userMsg = new ResearchMessage();
        userMsg.setSession(session);
        userMsg.setRole("user");
        userMsg.setContent(userContent != null ? userContent : "");
        return messageRepo.save(userMsg);
    }

    /** Persist the assistant turn after the stream finishes (success or failure). */
    @Transactional
    public ResearchMessage appendAssistantMessage(String sessionId, String assistantContent,
                                                  String artifactsJson) {
        ResearchSession session = sessionRepo.findById(sessionId)
                .orElseThrow(() -> new RuntimeException("Session not found: " + sessionId));
        ResearchMessage aiMsg = new ResearchMessage();
        aiMsg.setSession(session);
        aiMsg.setRole("assistant");
        aiMsg.setContent(assistantContent != null ? assistantContent : "");
        if (artifactsJson != null && !artifactsJson.isBlank()) {
            aiMsg.setCitations(artifactsJson);
        }
        return messageRepo.save(aiMsg);
    }

    public Page<ResearchSession> listForUser(User user, int page, int size) {
        return sessionRepo.findAllByUserOrderByCreatedAtDesc(user, PageRequest.of(page, size));
    }

    /** List sessions filtered by archived state, pinned chats first. */
    public Page<ResearchSession> listForUser(User user, int page, int size, boolean archived) {
        return sessionRepo.findAllByUserAndArchivedOrderByPinnedDescCreatedAtDesc(
                user, archived, PageRequest.of(page, size));
    }

    @Transactional
    public boolean setPinned(String sessionId, boolean pinned, User user) {
        return sessionRepo.findByIdAndUser(sessionId, user).map(s -> {
            s.setPinned(pinned);
            sessionRepo.save(s);
            return true;
        }).orElse(false);
    }

    @Transactional
    public boolean setArchived(String sessionId, boolean archived, User user) {
        return sessionRepo.findByIdAndUser(sessionId, user).map(s -> {
            s.setArchived(archived);
            // Archiving a pinned chat unpins it so it doesn't jump to the top on restore.
            if (archived) s.setPinned(false);
            sessionRepo.save(s);
            return true;
        }).orElse(false);
    }

    public Optional<ResearchSession> findSession(String sessionId, User user) {
        return sessionRepo.findByIdAndUser(sessionId, user);
    }

    @Transactional
    public boolean deleteSession(String sessionId, User user) {
        return sessionRepo.findByIdAndUser(sessionId, user).map(s -> {
            sessionRepo.delete(s);
            return true;
        }).orElse(false);
    }

    @Transactional
    public void deleteAllForUser(User user) {
        sessionRepo.deleteAll(sessionRepo.findAllByUser(user));
    }

    public List<ResearchMessage> getMessages(String sessionId, User user) {
        ResearchSession session = sessionRepo.findByIdAndUser(sessionId, user)
                .orElseThrow(() -> new RuntimeException("Session not found: " + sessionId));
        return messageRepo.findAllBySessionOrderByCreatedAtAsc(session);
    }

    @Transactional
    public boolean updateTitle(String sessionId, String newTitle, User user) {
        return sessionRepo.findByIdAndUser(sessionId, user).map(s -> {
            s.setTitle(newTitle.length() > 200 ? newTitle.substring(0, 200) : newTitle);
            sessionRepo.save(s);
            return true;
        }).orElse(false);
    }

    @Transactional
    public boolean updateMessageRating(String sessionId, String messageId, int rating, User user) {
        sessionRepo.findByIdAndUser(sessionId, user)
                .orElseThrow(() -> new RuntimeException("Session not found: " + sessionId));
        return messageRepo.findById(messageId).map(m -> {
            m.setRating(rating);
            messageRepo.save(m);
            return true;
        }).orElse(false);
    }

    /** Generate (or return existing) share token for a session. */
    @Transactional
    public String generateShareToken(String sessionId, User user) {
        ResearchSession session = sessionRepo.findByIdAndUser(sessionId, user)
                .orElseThrow(() -> new RuntimeException("Session not found: " + sessionId));
        if (session.getShareToken() == null) {
            session.setShareToken(java.util.UUID.randomUUID().toString().replace("-", ""));
            sessionRepo.save(session);
        }
        return session.getShareToken();
    }

    /** Return messages for a shared session identified by its share token. */
    public java.util.Optional<java.util.List<ResearchMessage>> getSharedMessages(String shareToken) {
        return sessionRepo.findByShareToken(shareToken)
                .map(s -> messageRepo.findAllBySessionOrderByCreatedAtAsc(s));
    }

    /** Delete all messages in a session starting from (and including) the given message ID. */
    @Transactional
    public boolean deleteMessagesFrom(String sessionId, String fromMessageId, User user) {
        ResearchSession session = sessionRepo.findByIdAndUser(sessionId, user)
                .orElse(null);
        if (session == null) return false;
        List<ResearchMessage> all = messageRepo.findAllBySessionOrderByCreatedAtAsc(session);
        boolean found = false;
        List<ResearchMessage> toDelete = new ArrayList<>();
        for (ResearchMessage m : all) {
            if (m.getId().equals(fromMessageId)) found = true;
            if (found) toDelete.add(m);
        }
        if (!toDelete.isEmpty()) messageRepo.deleteAll(toDelete);
        return true;
    }
}
