package com.miniorange.legalai.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.miniorange.legalai.client.PythonClient;
import com.miniorange.legalai.dto.ExtractionResult;
import com.miniorange.legalai.dto.request.ContractReviewRequest;
import com.miniorange.legalai.dto.request.RedlineRequest;
import com.miniorange.legalai.entity.Document;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.service.DocumentExtractionService;
import com.miniorange.legalai.service.DocumentService;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Wires to the real review_agent compliance pipeline (via legal_ai_platform's
 * POST /query, task_type=review — see PythonClient.reviewContract). There is no
 * "redline rewrite suggestion" or "missing mandatory clause checklist" concept
 * in the underlying pipeline: findings are ComplianceFinding records (dimension,
 * status, severity, contract_quote, rationale) against tenant-indexed policies.
 * Mapping below only surfaces real data — no fabricated suggestions/clauses.
 */
@RestController
@RequestMapping("/contracts")
public class ContractController {

    private final DocumentService documentService;
    private final DocumentExtractionService extractionService;
    private final PythonClient pythonClient;

    public ContractController(DocumentService documentService,
                              DocumentExtractionService extractionService,
                              PythonClient pythonClient) {
        this.documentService = documentService;
        this.extractionService = extractionService;
        this.pythonClient = pythonClient;
    }

    @PostMapping("/review")
    public ResponseEntity<Map<String, Object>> review(
            @RequestBody ContractReviewRequest body,
            @AuthenticationPrincipal User user) throws Exception {
        Document doc = documentService.getByIdAndOwner(body.getDocumentId(), user);
        JsonNode result = runReview(doc, user, "Review this contract for compliance risk against our policies.");
        return ResponseEntity.ok(mapReviewResponse(result));
    }

    @PostMapping("/redline")
    public ResponseEntity<Map<String, Object>> redline(
            @RequestBody RedlineRequest body,
            @AuthenticationPrincipal User user) throws Exception {
        Document doc = documentService.getByIdAndOwner(body.getDocumentId(), user);
        JsonNode result = runReview(doc, user, "Identify clauses in this contract that conflict with our policies.");
        return ResponseEntity.ok(mapRedlineResponse(result));
    }

    /** Extracts contract text (re-extracted from disk; not persisted after upload) and runs review_agent. */
    private JsonNode runReview(Document doc, User user, String query) throws Exception {
        byte[] bytes = Files.readAllBytes(Path.of(doc.getFilePath()));
        ExtractionResult extraction = extractionService.extract(
                bytes,
                doc.getContentType() != null ? doc.getContentType() : "application/octet-stream",
                doc.getName());
        if (!extraction.isSuccess() || extraction.getText() == null || extraction.getText().isBlank()) {
            throw new IllegalStateException("Could not extract text from this document for review");
        }
        if (user.getTenant() == null) {
            throw new IllegalStateException("User has no tenant workspace");
        }

        JsonNode response = pythonClient.reviewContract(
                query, user.getTenant().getId(), String.valueOf(user.getId()),
                extraction.getText(), doc.getName(), null);

        if (!response.path("success").asBoolean(true)) {
            throw new IllegalStateException(response.path("error").asText("Contract review failed"));
        }
        return response;
    }

    private Map<String, Object> mapReviewResponse(JsonNode response) {
        JsonNode report = response.path("artifacts").path("report");
        String summary = report.path("summary_markdown").asText(response.path("output").asText(""));

        List<Map<String, Object>> risks = new ArrayList<>();
        List<String> missingClauses = new ArrayList<>();
        for (JsonNode finding : report.path("findings")) {
            String status = finding.path("status").asText("");
            String dimension = finding.path("dimension_label").asText("Finding");
            if ("NON_COMPLIANT".equals(status) || "POLICY_CONFLICT".equals(status)) {
                String rationale = finding.path("rationale").asText("");
                Map<String, Object> risk = new LinkedHashMap<>();
                risk.put("kind", dimension);
                risk.put("level", mapSeverity(finding.path("severity").asText("info")));
                risk.put("note", rationale.isBlank()
                        ? "Flagged as " + status.toLowerCase().replace('_', ' ')
                        : rationale);
                risks.add(risk);
            } else if ("INSUFFICIENT_POLICY_CONTEXT".equals(status) || "INCONCLUSIVE".equals(status)) {
                missingClauses.add(dimension);
            }
        }

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("summary", summary);
        result.put("risks", risks);
        result.put("missingClauses", missingClauses);
        return result;
    }

    private Map<String, Object> mapRedlineResponse(JsonNode response) {
        JsonNode report = response.path("artifacts").path("report");
        List<Map<String, Object>> redlines = new ArrayList<>();
        int i = 0;
        for (JsonNode finding : report.path("findings")) {
            String status = finding.path("status").asText("");
            if (!"NON_COMPLIANT".equals(status) && !"POLICY_CONFLICT".equals(status)) continue;
            i++;

            String quote = finding.path("contract_quote").asText("");
            String rationale = finding.path("rationale").asText("Flagged during compliance review.");
            String policyTitle = finding.hasNonNull("metadata") && finding.path("metadata").hasNonNull("policy_title")
                    ? finding.path("metadata").path("policy_title").asText()
                    : null;

            Map<String, Object> redline = new LinkedHashMap<>();
            redline.put("id", "rl-" + i);
            redline.put("clause", finding.path("dimension_label").asText("Clause"));
            redline.put("severity", mapSeverity(finding.path("severity").asText("info")));
            redline.put("issue", quote.isBlank() ? rationale : rationale + " Quoted: \"" + quote + "\"");
            // No rewrite-suggestion concept exists in the underlying pipeline — surface
            // the real matched policy instead of inventing specific redline text.
            redline.put("suggestion", policyTitle != null
                    ? "Align this clause with policy: " + policyTitle
                    : "No specific policy matched — flag for manual legal review.");
            if (policyTitle != null) redline.put("playbook", policyTitle);
            redlines.add(redline);
        }
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("redlines", redlines);
        return result;
    }

    private String mapSeverity(String severity) {
        return switch (severity) {
            case "critical" -> "High";
            case "important" -> "Medium";
            default -> "Low";
        };
    }
}
