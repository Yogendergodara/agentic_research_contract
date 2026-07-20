package com.miniorange.legalai.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.client.PythonClient;
import com.miniorange.legalai.entity.ResearchSession;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.normalization.NormalizedPayload;
import com.miniorange.legalai.normalization.NormalizedInput;
import com.miniorange.legalai.normalization.NormalizationService;
import com.miniorange.legalai.service.ConnectorRegistrationService;
import com.miniorange.legalai.service.GuestRateLimitService;
import com.miniorange.legalai.service.SessionService;
import com.miniorange.legalai.security.PermissionResolver;
import com.miniorange.legalai.util.LicenseUtils;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import java.util.regex.Pattern;

@RestController
@RequestMapping("/chat")
public class ChatController {

    private final NormalizationService normalizationService;
    private final PythonClient pythonClient;
    private final SessionService sessionService;
    private final GuestRateLimitService guestRateLimitService;
    private final ConnectorRegistrationService connectorRegistrationService;
    private final ObjectMapper objectMapper;
    private final ExecutorService streamingExecutor;

    public ChatController(NormalizationService normalizationService,
                          PythonClient pythonClient,
                          SessionService sessionService,
                          GuestRateLimitService guestRateLimitService,
                          ConnectorRegistrationService connectorRegistrationService,
                          ObjectMapper objectMapper,
                          @Qualifier("streamingExecutor") ExecutorService streamingExecutor) {
        this.normalizationService         = normalizationService;
        this.pythonClient                 = pythonClient;
        this.sessionService               = sessionService;
        this.guestRateLimitService        = guestRateLimitService;
        this.connectorRegistrationService = connectorRegistrationService;
        this.objectMapper                 = objectMapper;
        this.streamingExecutor            = streamingExecutor;
    }

    /**
     * Main research/chat endpoint.
     *
     * Accepts multipart/form-data:
     *   - "request"   (required) JSON: { message, sessionId?, mode, deep, matterId?, projectId?, urls? }
     *   - "documents" (optional) one or more document files (PDF, DOCX, XLSX…)
     *   - "images"    (optional) one or more image files
     *
     * Returns text/event-stream (SSE) proxied from the Python AI service.
     * Deep research can take 15-30 minutes; emitter timeout is set to 35 minutes.
     */
    @PostMapping(value = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter stream(
            @RequestPart("request") String requestJson,
            @RequestPart(value = "documents", required = false) List<MultipartFile> documents,
            @RequestPart(value = "images",    required = false) List<MultipartFile> images,
            Authentication authentication,
            HttpServletRequest httpRequest) {

        // 35 minutes — covers deep research worst case (15-30 min typically)
        SseEmitter emitter = new SseEmitter(2_100_000L);

        streamingExecutor.execute(() -> {
            try {
                ChatRequest req = objectMapper.readValue(requestJson, ChatRequest.class);
                boolean isGuest = authentication == null
                        || !authentication.isAuthenticated()
                        || "anonymousUser".equals(authentication.getPrincipal());

                if (isGuest) {
                    handleGuestStream(req, documents, images, httpRequest, emitter);
                } else {
                    handleAuthenticatedStream(req, documents, images, authentication, emitter);
                }
            } catch (Exception e) {
                try {
                    emitter.send(SseEmitter.event().data(
                            objectMapper.writeValueAsString(Map.of(
                                    "error",
                                    e.getMessage() != null ? e.getMessage() : "Stream failed"
                            ))));
                } catch (Exception ignored) {}
                emitter.complete();
            }
        });

        return emitter;
    }

    private void handleGuestStream(ChatRequest req,
                                   List<MultipartFile> documents,
                                   List<MultipartFile> images,
                                   HttpServletRequest httpRequest,
                                   SseEmitter emitter) throws Exception {
        String clientIp = resolveClientIp(httpRequest);
        if (!guestRateLimitService.tryConsume(clientIp)) {
            emitter.send(SseEmitter.event().data("{\"error\":\"GUEST_LIMIT_REACHED\"}"));
            emitter.complete();
            return;
        }

        String guestSessionId = req.getSessionId() != null ? req.getSessionId() : UUID.randomUUID().toString();

        List<NormalizedInput> normalizedInputs = normalizationService.normalizeAll(
                "guest:" + clientIp, req.getMessage(), documents, images, req.getUrls());

        NormalizedPayload payload = NormalizedPayload.builder()
                .requestId(UUID.randomUUID().toString())
                .session(NormalizedPayload.SessionContext.builder()
                        .sessionId(guestSessionId)
                        .mode(req.getMode() != null ? req.getMode() : "research")
                        .deep(req.isDeep())
                        .build())
                .auth(NormalizedPayload.AuthContext.builder()
                        .userId("guest:" + clientIp)
                        .license("free")
                        .role("guest")
                        .permissions(List.of())
                        .build())
                .inputs(normalizedInputs)
                .history(List.of())
                .build();

        // Emit session ID so the frontend can track it for multi-turn
        emitter.send(SseEmitter.event().data(
                objectMapper.writeValueAsString(Map.of("sessionId", guestSessionId))));

        // No DB persistence for guests
        pythonClient.stream(payload, emitter, chunk -> {}, artifacts -> {}, () -> {});
    }

    private static final Pattern ATTACHED_MARKER_RE =
            Pattern.compile("\\n?\\[Attached:\\s*(.+?)\\]\\s*$", Pattern.CASE_INSENSITIVE);

    private void handleAuthenticatedStream(ChatRequest req,
                                           List<MultipartFile> documents,
                                           List<MultipartFile> images,
                                           Authentication authentication,
                                           SseEmitter emitter) throws Exception {
        User user        = (User) authentication.getPrincipal();
        String namespace = user.getTenant() != null ? user.getTenant().getId()
                                                    : String.valueOf(user.getId());

        // Persistable user text: ensure uploaded filenames are recorded as
        // trailing [Attached: name] markers so file cards survive refresh.
        String persistUserContent = ensureAttachedMarkers(req.getMessage(), documents);
        String titleSource = stripAttachedMarkers(persistUserContent);

        List<NormalizedInput> normalizedInputs = normalizationService.normalizeAll(
                namespace, req.getMessage(), documents, images, req.getUrls());

        String clientSessionId = req.getSessionId() != null
                ? req.getSessionId()
                : UUID.randomUUID().toString();

        ResearchSession session = sessionService.findOrCreate(
                clientSessionId, user, titleSource, req.getMode(),
                req.isDeep(), req.getMatterId(), req.getProjectId());

        // Load history BEFORE saving this turn (avoid echoing the new user msg).
        List<NormalizedPayload.HistoryMessage> history = sessionService
                .getMessages(session.getId(), user).stream()
                .map(m -> NormalizedPayload.HistoryMessage.builder()
                        .role(m.getRole())
                        .content(m.getContent())
                        .build())
                .toList();

        // Save user turn immediately — attachment markers must survive stream
        // failures / nginx timeouts / refresh mid-run.
        sessionService.appendUserMessage(session.getId(), persistUserContent);

        List<String> sourceIds = connectorRegistrationService.getActiveSourceIds(user);
        List<String> groups = resolveGroups(user);
        java.util.Map<String, Object> userAcl = java.util.Map.of(
                "email",  user.getEmailId(),
                "groups", groups
        );

        NormalizedPayload payload = NormalizedPayload.builder()
                .requestId(UUID.randomUUID().toString())
                .session(NormalizedPayload.SessionContext.builder()
                        .sessionId(session.getId())
                        .matterId(req.getMatterId())
                        .projectId(req.getProjectId())
                        .mode(req.getMode() != null ? req.getMode() : "research")
                        .deep(req.isDeep())
                        .build())
                .auth(NormalizedPayload.AuthContext.builder()
                        .userId(String.valueOf(user.getId()))
                        .tenantId(user.getTenant() != null ? user.getTenant().getId() : null)
                        .license(LicenseUtils.resolve(user))
                        .role(LicenseUtils.resolve(user))
                        .permissions(PermissionResolver.forLicense(LicenseUtils.resolveEnum(user)))
                        .build())
                .inputs(normalizedInputs)
                .history(history)
                .connectedSourceIds(sourceIds)
                .userAcl(userAcl)
                .build();

        // Emit session ID first — frontend needs it for multi-turn continuity
        emitter.send(SseEmitter.event().data(
                objectMapper.writeValueAsString(Map.of("sessionId", session.getId()))));

        AtomicReference<StringBuilder> responseBuffer = new AtomicReference<>(new StringBuilder());
        AtomicReference<String> artifactsRef = new AtomicReference<>("");
        AtomicBoolean assistantSaved = new AtomicBoolean(false);

        pythonClient.stream(
                payload,
                emitter,
                chunk -> responseBuffer.get().append(chunk),
                artifacts -> artifactsRef.set(artifacts),
                () -> {
                    if (!assistantSaved.compareAndSet(false, true)) return;
                    String assistant = resolveAssistantContent(
                            responseBuffer.get().toString(), artifactsRef.get());
                    if (assistant == null || assistant.isBlank()) {
                        assistant = "Unable to complete this request. Please try again.";
                    }
                    sessionService.appendAssistantMessage(
                            session.getId(), assistant, artifactsRef.get());
                }
        );
    }

    /**
     * Ensure each uploaded document filename appears as a trailing
     * {@code [Attached: name]} marker (idempotent if the client already sent one).
     */
    static String ensureAttachedMarkers(String message, List<MultipartFile> documents) {
        String base = message != null ? message : "";
        if (documents == null || documents.isEmpty()) {
            return base;
        }
        StringBuilder out = new StringBuilder(base);
        for (MultipartFile file : documents) {
            if (file == null || file.isEmpty()) continue;
            String name = file.getOriginalFilename();
            if (name == null || name.isBlank()) continue;
            name = name.trim();
            String marker = "[Attached: " + name + "]";
            if (out.toString().contains(marker)) continue;
            if (!out.isEmpty() && out.charAt(out.length() - 1) != '\n') {
                out.append('\n');
            }
            out.append(marker);
        }
        return out.toString();
    }

    /** Strip trailing {@code [Attached: …]} markers for titles / display prompts. */
    static String stripAttachedMarkers(String message) {
        if (message == null || message.isBlank()) return "";
        String text = message;
        while (true) {
            var matcher = ATTACHED_MARKER_RE.matcher(text);
            if (!matcher.find()) break;
            text = text.substring(0, matcher.start()).stripTrailing();
        }
        return text.isBlank() ? message.strip() : text;
    }

    /**
     * Choose the content to persist for the assistant turn. Prefer the
     * authoritative post-processed report from the artifacts payload (the same
     * text the UI renders after streaming) over the raw concatenated stream
     * buffer. This keeps the reloaded conversation identical to the live view
     * and avoids persisting any duplicated/draft stream text.
     */
    private String resolveAssistantContent(String streamedBuffer, String artifactsJson) {
        String streamed = streamedBuffer != null ? streamedBuffer : "";
        if (artifactsJson != null && !artifactsJson.isBlank()) {
            try {
                JsonNode root = objectMapper.readTree(artifactsJson);
                JsonNode report = root.path("research").path("report");
                if (report.isTextual() && !report.asText().isBlank()) {
                    String artifact = report.asText();
                    if (streamed.isBlank()) return artifact;
                    if (artifact.length() >= streamed.length()) return artifact;
                    if (streamed.length() > artifact.length() * 1.08) return streamed;
                    return artifact;
                }
            } catch (Exception ignored) {
                // Fall back to the streamed buffer on any parse failure.
            }
        }
        return streamed;
    }

    /**
     * Authentication principal entities can be detached by the time the
     * streaming executor runs. Tenant roles are only used as optional ACL hints,
     * so do not fail chat generation if Hibernate cannot lazy-load them.
     */
    private List<String> resolveGroups(User user) {
        try {
            return user.getTenantRoles() != null
                    ? user.getTenantRoles().stream()
                            .map(r -> r.getRole() != null ? r.getRole().getName().name() : "")
                            .filter(s -> !s.isBlank())
                            .toList()
                    : List.of();
        } catch (RuntimeException ignored) {
            return List.of();
        }
    }

    /** List the authenticated user's research sessions, pinned first then newest. */
    @GetMapping("/sessions")
    public ResponseEntity<List<SessionSummaryDto>> listSessions(
            Authentication authentication,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size,
            @RequestParam(defaultValue = "false") boolean archived) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        List<SessionSummaryDto> dtos = sessionService.listForUser(user, page, size, archived)
                .getContent()
                .stream()
                .map(s -> new SessionSummaryDto(
                        s.getId(), s.getTitle(), s.getMode(),
                        s.getCreatedAt() != null ? s.getCreatedAt().toString() : null,
                        s.isPinned(), s.isArchived()))
                .toList();
        return ResponseEntity.ok(dtos);
    }

    /** Pin or unpin a session owned by the authenticated user. */
    @PatchMapping("/sessions/{id}/pin")
    public ResponseEntity<Void> setPinned(
            @PathVariable String id,
            @RequestBody PinRequest body,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        boolean updated = sessionService.setPinned(id, body.pinned(), user);
        return updated ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    /** Archive or restore a session owned by the authenticated user. */
    @PatchMapping("/sessions/{id}/archive")
    public ResponseEntity<Void> setArchived(
            @PathVariable String id,
            @RequestBody ArchiveRequest body,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        boolean updated = sessionService.setArchived(id, body.archived(), user);
        return updated ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    /** Delete a single session owned by the authenticated user. */
    @DeleteMapping("/sessions/{id}")
    public ResponseEntity<Void> deleteSession(
            @PathVariable String id,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        boolean deleted = sessionService.deleteSession(id, user);
        return deleted ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    /** Delete all sessions for the authenticated user. */
    @DeleteMapping("/sessions")
    public ResponseEntity<Void> deleteAllSessions(Authentication authentication) {
        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        sessionService.deleteAllForUser(user);
        return ResponseEntity.noContent().build();
    }

    /** Return all messages in a session that belongs to the authenticated user. */
    @GetMapping("/sessions/{id}/messages")
    public ResponseEntity<List<MessageDto>> getSessionMessages(
            @PathVariable String id,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        try {
            List<MessageDto> dtos = sessionService.getMessages(id, user)
                    .stream()
                    .map(m -> new MessageDto(
                            m.getId(), m.getRole(), m.getContent(), m.getCitations(),
                            m.getCreatedAt() != null ? m.getCreatedAt().toString() : null))
                    .toList();
            return ResponseEntity.ok(dtos);
        } catch (RuntimeException e) {
            return ResponseEntity.notFound().build();
        }
    }

    /** Update the title of a session owned by the authenticated user. */
    @PatchMapping("/sessions/{id}/title")
    public ResponseEntity<Void> updateTitle(
            @PathVariable String id,
            @RequestBody TitleRequest body,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        if (body.title() == null || body.title().isBlank()) {
            return ResponseEntity.badRequest().build();
        }
        User user = (User) authentication.getPrincipal();
        boolean updated = sessionService.updateTitle(id, body.title().trim(), user);
        return updated ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    /** Record thumbs-up (+1) or thumbs-down (−1) feedback on a specific message. */
    @PostMapping("/sessions/{sessionId}/messages/{messageId}/feedback")
    public ResponseEntity<Void> recordFeedback(
            @PathVariable String sessionId,
            @PathVariable String messageId,
            @RequestBody FeedbackRequest body,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        if (body.rating() != 1 && body.rating() != -1) {
            return ResponseEntity.badRequest().build();
        }
        User user = (User) authentication.getPrincipal();
        boolean updated = sessionService.updateMessageRating(sessionId, messageId, body.rating(), user);
        return updated ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    /** Generate a share token for the session and return a shareable URL path. */
    @PostMapping("/sessions/{id}/share")
    public ResponseEntity<Map<String, String>> shareSession(
            @PathVariable String id,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        try {
            String token = sessionService.generateShareToken(id, user);
            return ResponseEntity.ok(Map.of("shareToken", token));
        } catch (RuntimeException e) {
            return ResponseEntity.notFound().build();
        }
    }

    /** Return messages for a shared (public) session — no auth required. */
    @GetMapping("/share/{token}")
    public ResponseEntity<List<MessageDto>> getSharedSession(@PathVariable String token) {
        return sessionService.getSharedMessages(token)
                .map(msgs -> ResponseEntity.ok(msgs.stream()
                        .map(m -> new MessageDto(
                                m.getId(), m.getRole(), m.getContent(), m.getCitations(),
                                m.getCreatedAt() != null ? m.getCreatedAt().toString() : null))
                        .toList()))
                .orElse(ResponseEntity.notFound().build());
    }

    /** Delete all messages in a session from (and including) a given message — used for edit+resubmit and regenerate. */
    @DeleteMapping("/sessions/{sessionId}/messages/from/{messageId}")
    public ResponseEntity<Void> deleteMessagesFrom(
            @PathVariable String sessionId,
            @PathVariable String messageId,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        boolean ok = sessionService.deleteMessagesFrom(sessionId, messageId, user);
        return ok ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    /** List saved memory entries for the authenticated user (proxied from Python). */
    @GetMapping("/memories")
    public ResponseEntity<String> getMemories(
            @RequestParam(required = false) String projectId,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        String userId   = String.valueOf(user.getId());
        String tenantId = user.getTenant() != null ? user.getTenant().getId() : null;
        String json = pythonClient.getMemories(userId, tenantId, projectId);
        return ResponseEntity.ok()
                .header("Content-Type", "application/json")
                .body(json);
    }

    /** Delete a named memory file for the authenticated user (proxied to Python). */
    @DeleteMapping("/memories/{filename}")
    public ResponseEntity<Void> deleteMemory(
            @PathVariable String filename,
            @RequestParam(required = false) String projectId,
            Authentication authentication) {

        if (authentication == null || !authentication.isAuthenticated()
                || "anonymousUser".equals(authentication.getPrincipal())) {
            return ResponseEntity.status(401).build();
        }
        User user = (User) authentication.getPrincipal();
        String userId   = String.valueOf(user.getId());
        String tenantId = user.getTenant() != null ? user.getTenant().getId() : null;
        boolean ok = pythonClient.deleteMemory(userId, tenantId, filename, projectId);
        return ok ? ResponseEntity.noContent().build() : ResponseEntity.notFound().build();
    }

    public record SessionSummaryDto(String id, String title, String mode, String createdAt,
                                    boolean pinned, boolean archived) {}
    public record MessageDto(String id, String role, String content, String citations, String createdAt) {}
    public record TitleRequest(String title) {}
    public record FeedbackRequest(int rating) {}
    public record PinRequest(boolean pinned) {}
    public record ArchiveRequest(boolean archived) {}

    private static String resolveClientIp(HttpServletRequest request) {
        String forwarded = request.getHeader("X-Forwarded-For");
        if (forwarded != null && !forwarded.isBlank()) {
            return forwarded.split(",")[0].trim();
        }
        return request.getRemoteAddr();
    }

    /** Request body DTO */
    public static class ChatRequest {
        private String sessionId;
        private String message;
        private String mode = "research";
        private boolean deep = false;
        private String matterId;
        private String projectId;
        private List<String> urls;

        public String getSessionId()  { return sessionId; }
        public String getMessage()    { return message; }
        public String getMode()       { return mode; }
        public boolean isDeep()       { return deep; }
        public String getMatterId()   { return matterId; }
        public String getProjectId()  { return projectId; }
        public List<String> getUrls() { return urls; }
    }
}
