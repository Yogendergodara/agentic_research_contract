package com.miniorange.legalai.client;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.miniorange.legalai.normalization.NormalizedInput;
import com.miniorange.legalai.normalization.NormalizedPayload;
import com.miniorange.legalai.service.JwtService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedList;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

/**
 * Proxies requests to the Python AI service (legal_ai_platform on :8000) and
 * forwards the SSE stream to the browser.
 *
 * Python AI contract — POST /api/v1/query
 *   Request:  { query, research_type, ui_mode, files, session_id, user_id, tenant_id, role }
 *   Response: text/event-stream
 *     data: {"event":"intent_detected","intent":"LEGAL_RESEARCH","confidence":0.95,...}
 *     data: {"event":"routing_decided","decision":"research_agent","agent":"research"}
 *     data: {"event":"group_start","group_title":"..."}
 *     data: {"content":"token chunk"}
 *     data: {"artifacts":{...}}
 *     data: [DONE]
 *
 * Intent classification and agent routing are handled entirely by Python.
 * The call is intentionally blocking; callers must run it in a virtual-thread executor.
 */
@Service
public class PythonClient {

    private static final Logger log = LoggerFactory.getLogger(PythonClient.class);

    private final String pythonAiUrl;
    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;
    private final JwtService jwtService;

    public PythonClient(
            @Value("${python.client.url:http://localhost:8000}") String pythonAiUrl,
            ObjectMapper objectMapper,
            JwtService jwtService) {
        this.pythonAiUrl = pythonAiUrl;
        this.objectMapper = objectMapper;
        this.jwtService = jwtService;
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(30))
                .build();
    }

    /** Mints the Bearer token attached to every call to legal-ai-platform (see JwtService). */
    private String bearerHeader(String userId, String tenantId) {
        String effectiveUserId = (userId != null && !userId.isBlank()) ? userId : "anonymous";
        return "Bearer " + jwtService.generateInternalServiceToken(effectiveUserId, tenantId);
    }

    /**
     * POST the normalized payload to Python and forward the SSE stream to the browser.
     *
     * @param payload     fully assembled, auth-enriched request
     * @param emitter     SseEmitter connected to the browser
     * @param onChunk     called for each content text chunk (accumulates for DB persistence)
     * @param onArtifacts called once with the raw artifacts JSON string when received
     * @param onComplete  called when the stream ends cleanly (triggers session save)
     */
    public void stream(NormalizedPayload payload,
                       SseEmitter emitter,
                       Consumer<String> onChunk,
                       Consumer<String> onArtifacts,
                       Runnable onComplete) {
        try {
            V1AgentRequest agentRequest = buildV1AgentRequest(payload);
            String bodyJson = objectMapper.writeValueAsString(agentRequest);
            String authHeader = bearerHeader(agentRequest.user_id, agentRequest.tenant_id);

            // Request SSE streaming — Python platform auto-detects Accept: text/event-stream
            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(pythonAiUrl + "/api/v1/query"))
                    .header("Content-Type", "application/json")
                    .header("Accept", "text/event-stream")
                    .header("Authorization", authHeader)
                    .POST(HttpRequest.BodyPublishers.ofString(bodyJson, StandardCharsets.UTF_8))
                    .timeout(Duration.ofMinutes(35))   // deep research can take 15-30 min
                    .build();

            var response = httpClient.send(request, HttpResponse.BodyHandlers.ofLines());

            if (response.statusCode() >= 400) {
                try {
                    emitter.send(SseEmitter.event().data(
                            "{\"error\":\"AI service error: " + response.statusCode() + "\"}"));
                    emitter.complete();
                } catch (Exception ignored) {}
                // Still persist the user turn's assistant placeholder via onComplete.
                safeComplete(onComplete);
                return;
            }

            // Python always returns SSE when Accept: text/event-stream is sent.
            // Forward each event line as it arrives.
            var lineIt = response.body().iterator();
            while (lineIt.hasNext()) {
                String line = lineIt.next();
                if (forwardSseLine(line, emitter, onChunk, onArtifacts)) {
                    break; // [DONE] received
                }
            }

            emitter.send(SseEmitter.event().data("[DONE]"));
            emitter.complete();
            safeComplete(onComplete);

        } catch (Exception e) {
            log.error("Python AI stream error: {}", e.getMessage(), e);
            try {
                emitter.send(SseEmitter.event().data(
                        "{\"error\":\"AI service unavailable. Please try again.\"}"));
            } catch (Exception ignored) {}
            try {
                emitter.completeWithError(e);
            } catch (Exception ignored) {}
            // User message was already saved; still record an assistant row.
            safeComplete(onComplete);
        }
    }

    private static void safeComplete(Runnable onComplete) {
        if (onComplete == null) return;
        try {
            onComplete.run();
        } catch (Exception ex) {
            log.warn("Stream onComplete failed: {}", ex.getMessage());
        }
    }

    /**
     * Forwards one SSE data line to the browser.
     * Extracts content chunks for accumulation and artifacts JSON for DB persistence.
     *
     * @return true when the [DONE] sentinel is received (caller should stop reading)
     */
    private boolean forwardSseLine(String line,
                                   SseEmitter emitter,
                                   Consumer<String> onChunk,
                                   Consumer<String> onArtifacts) throws Exception {
        if (!line.startsWith("data: ")) return false;
        String data = line.substring(6).trim();
        if ("[DONE]".equals(data)) return true;

        try {
            JsonNode node = objectMapper.readTree(data);

            JsonNode content = node.path("content");
            if (!content.isMissingNode() && !content.isNull()) {
                onChunk.accept(content.asText());
            }

            JsonNode artifacts = node.path("artifacts");
            if (!artifacts.isMissingNode() && !artifacts.isNull()) {
                onArtifacts.accept(artifacts.toString());
            }
        } catch (Exception ignored) {}

        emitter.send(SseEmitter.event().data(data));
        return false;
    }

    /**
     * Convert NormalizedPayload → V1AgentRequest for the Python /api/v1/query endpoint.
     * Intent classification and agent routing are handled by Python — no task_type needed.
     */
    private V1AgentRequest buildV1AgentRequest(NormalizedPayload payload) {
        // Keep the user message clean for intent classification. Do NOT append
        // extracted PDF/DOC text into ``query`` — that previously caused
        // "summarize this pdf" + attachment to be misrouted to research/web search
        // because the document body looked like a legal research topic.
        String query = payload.getInputs().stream()
                .filter(i -> i.getType() == NormalizedInput.Type.TEXT)
                .map(NormalizedInput::getExtractedText)
                .filter(t -> t != null && !t.isBlank())
                .findFirst()
                .orElse("");

        boolean isDeep = payload.getSession() != null && payload.getSession().isDeep();
        String researchType = isDeep ? "deep" : "normal";
        String sessionId  = payload.getSession() != null ? payload.getSession().getSessionId() : null;
        String uiMode     = payload.getSession() != null ? payload.getSession().getMode()      : null;
        String projectId  = payload.getSession() != null ? payload.getSession().getProjectId() : null;

        String userId   = payload.getAuth() != null ? payload.getAuth().getUserId()   : null;
        String tenantId = payload.getAuth() != null ? payload.getAuth().getTenantId() : null;
        String role     = payload.getAuth() != null ? payload.getAuth().getRole()     : null;

        // Pass extracted document text in ``files`` so SummaryAgent / DOC_PARSING
        // can summarize without polluting the intent classifier query.
        List<Map<String, String>> files = new ArrayList<>();
        for (NormalizedInput input : payload.getInputs()) {
            if (input.getType() == NormalizedInput.Type.DOCUMENT) {
                Map<String, String> ref = new HashMap<>();
                ref.put("name", input.getSourceName() != null ? input.getSourceName() : "document");
                ref.put("type", "document");
                if (input.getExtractedText() != null && !input.getExtractedText().isBlank()) {
                    ref.put("content", input.getExtractedText());
                    ref.put("text", input.getExtractedText());
                }
                files.add(ref);
            }
        }

        // Token-aware history trimming: keep most recent messages within budget
        List<Map<String, String>> conversationHistory = null;
        if (payload.getHistory() != null && !payload.getHistory().isEmpty()) {
            conversationHistory = trimHistory(payload.getHistory());
        }

        return new V1AgentRequest(
                query,
                researchType,
                sessionId,
                userId,
                tenantId,
                role,
                uiMode,
                projectId,
                files.isEmpty() ? null : files,
                conversationHistory
        );
    }

    /**
     * Fetch the memory index for a user/project from the Python service.
     * Returns the raw JSON array string, or "[]" on error.
     */
    public String getMemories(String userId, String tenantId, String projectId) {
        try {
            String url = pythonAiUrl + "/api/v1/memories";
            if (projectId != null && !projectId.isBlank()) {
                url += "?project_id=" + projectId;
            }
            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create(url))
                    .header("X-User-Id", userId != null ? userId : "")
                    .header("X-Tenant-Id", tenantId != null ? tenantId : "")
                    .header("Authorization", bearerHeader(userId, tenantId))
                    .GET()
                    .timeout(Duration.ofSeconds(10))
                    .build();
            HttpResponse<String> resp = httpClient.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
            return resp.statusCode() < 400 ? resp.body() : "[]";
        } catch (Exception e) {
            log.warn("getMemories failed: {}", e.getMessage());
            return "[]";
        }
    }

    /**
     * Delete a named memory file via the Python service.
     * Returns true when the Python service returned 2xx.
     */
    public boolean deleteMemory(String userId, String tenantId, String filename, String projectId) {
        try {
            String url = pythonAiUrl + "/api/v1/memories/" + filename;
            if (projectId != null && !projectId.isBlank()) {
                url += "?project_id=" + projectId;
            }
            HttpRequest req = HttpRequest.newBuilder()
                    .uri(URI.create(url))
                    .header("X-User-Id", userId != null ? userId : "")
                    .header("X-Tenant-Id", tenantId != null ? tenantId : "")
                    .header("Authorization", bearerHeader(userId, tenantId))
                    .DELETE()
                    .timeout(Duration.ofSeconds(10))
                    .build();
            HttpResponse<String> resp = httpClient.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
            return resp.statusCode() < 400;
        } catch (Exception e) {
            log.warn("deleteMemory failed: {}", e.getMessage());
            return false;
        }
    }

    /**
     * Run the real review_agent compliance pipeline via legal_ai_platform's
     * plain {@code POST /query} gateway (NOT {@code /api/v1/query} — that route
     * is intent-classification-only and cannot reach the review agent). Blocking;
     * callers must run this on a virtual thread. Review runs multiple LLM calls
     * per finding, so this uses a longer timeout than the chat streaming path.
     *
     * @return the parsed {@code AgentResponse} JSON (agent, task_type, success,
     *         output, artifacts.report.findings[], ...)
     */
    public JsonNode reviewContract(String query, String tenantId, String userId,
                                   String contractText, String contractTitle, String contractType) {
        try {
            Map<String, Object> body = new HashMap<>();
            body.put("query", query);
            body.put("task_type", "review");
            body.put("tenant_id", tenantId);
            body.put("user_id", userId);
            body.put("contract_text", contractText);
            body.put("contract_title", contractTitle);
            if (contractType != null && !contractType.isBlank()) {
                body.put("contract_type", contractType);
            }
            String json = objectMapper.writeValueAsString(body);

            HttpRequest request = HttpRequest.newBuilder()
                    .uri(URI.create(pythonAiUrl + "/query"))
                    .header("Content-Type", "application/json")
                    .header("Authorization", bearerHeader(userId, tenantId))
                    .POST(HttpRequest.BodyPublishers.ofString(json, StandardCharsets.UTF_8))
                    .timeout(Duration.ofMinutes(5))
                    .build();

            HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
            if (response.statusCode() >= 400) {
                throw new RuntimeException("Review request failed: HTTP " + response.statusCode() + ": " + response.body());
            }
            return objectMapper.readTree(response.body());
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new RuntimeException("Review request failed: " + e.getMessage(), e);
        }
    }

    /**
     * Token-aware trim: keep the most recent messages that fit within the
     * character budget (≈ 6 000 tokens) and the hard message ceiling.
     * Newest messages are always preferred; oldest are dropped first.
     */
    private List<Map<String, String>> trimHistory(List<NormalizedPayload.HistoryMessage> history) {
        final int MAX_CHARS    = 24_000; // ~6 000 tokens at 4 chars/token
        final int MAX_MESSAGES = 40;
        int chars = 0;
        LinkedList<Map<String, String>> kept = new LinkedList<>();
        for (int i = history.size() - 1; i >= 0; i--) {
            String content = history.get(i).getContent();
            if (chars + content.length() > MAX_CHARS && !kept.isEmpty()) break;
            Map<String, String> entry = new HashMap<>();
            entry.put("role", history.get(i).getRole());
            entry.put("content", content);
            kept.addFirst(entry);
            chars += content.length();
            if (kept.size() >= MAX_MESSAGES) break;
        }
        return kept;
    }

    // -----------------------------------------------------------------------
    // Python AI service request contracts
    // -----------------------------------------------------------------------

    /** Request body for POST /api/v1/query — intent-based routing, no explicit task_type. */
    static final class V1AgentRequest {
        public final String query;
        public final String research_type;
        public final String session_id;
        public final String user_id;
        public final String tenant_id;
        public final String role;
        public final String ui_mode;
        public final String project_id;
        public final List<Map<String, String>> files;
        public final List<Map<String, String>> conversation_history;

        V1AgentRequest(String query, String research_type, String session_id,
                       String user_id, String tenant_id, String role,
                       String ui_mode, String project_id,
                       List<Map<String, String>> files,
                       List<Map<String, String>> conversation_history) {
            this.query                = query;
            this.research_type        = research_type;
            this.session_id           = session_id;
            this.user_id              = user_id;
            this.tenant_id            = tenant_id;
            this.role                 = role;
            this.ui_mode              = ui_mode;
            this.project_id           = project_id;
            this.files                = files;
            this.conversation_history = conversation_history;
        }
    }
}
