package com.miniorange.legalai.controller;

import com.miniorange.legalai.dto.PolicyDocumentResponse;
import com.miniorange.legalai.dto.PolicyFolderResponse;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.service.PolicyService;
import org.springframework.core.io.InputStreamResource;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/knowledge/policies")
public class PolicyController {

    private final PolicyService policyService;

    public PolicyController(PolicyService policyService) {
        this.policyService = policyService;
    }

    // ── Folders ───────────────────────────────────────────────────────────────

    @GetMapping("/folders")
    public ResponseEntity<List<PolicyFolderResponse>> listFolders(Authentication auth) {
        return ResponseEntity.ok(policyService.listFolders(user(auth)));
    }

    @PostMapping("/folders")
    public ResponseEntity<PolicyFolderResponse> createFolder(
            @RequestBody Map<String, String> body,
            Authentication auth) {
        PolicyFolderResponse resp = policyService.createFolder(body.get("name"), user(auth));
        return ResponseEntity.status(HttpStatus.CREATED).body(resp);
    }

    @DeleteMapping("/folders/{folderId}")
    public ResponseEntity<Void> deleteFolder(@PathVariable String folderId, Authentication auth) {
        policyService.deleteFolder(folderId, user(auth));
        return ResponseEntity.noContent().build();
    }

    // ── Documents ─────────────────────────────────────────────────────────────

    @GetMapping("/folders/{folderId}/documents")
    public ResponseEntity<List<PolicyDocumentResponse>> listDocuments(
            @PathVariable String folderId, Authentication auth) {
        return ResponseEntity.ok(policyService.listDocuments(folderId, user(auth)));
    }

    @PostMapping(value = "/folders/{folderId}/documents", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<PolicyDocumentResponse> uploadDocument(
            @PathVariable String folderId,
            @RequestParam("file") MultipartFile file,
            Authentication auth) {
        try {
            PolicyDocumentResponse resp = policyService.uploadDocument(folderId, file, user(auth));
            return ResponseEntity.status(HttpStatus.CREATED).body(resp);
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().build();
        } catch (Exception e) {
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).build();
        }
    }

    @GetMapping("/documents/{docId}/view")
    public ResponseEntity<Resource> viewDocument(@PathVariable String docId, Authentication auth) throws IOException {
        PolicyService.DocumentResource res = policyService.getDocumentContent(docId, user(auth));
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION, "inline; filename=\"" + res.filename() + "\"")
                .contentType(MediaType.parseMediaType(res.contentType()))
                .contentLength(res.sizeBytes())
                .body(new InputStreamResource(java.nio.file.Files.newInputStream(res.file())));
    }

    @GetMapping("/documents/{docId}/download")
    public ResponseEntity<Resource> downloadDocument(@PathVariable String docId, Authentication auth) throws IOException {
        PolicyService.DocumentResource res = policyService.getDocumentContent(docId, user(auth));
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"" + res.filename() + "\"")
                .contentType(MediaType.parseMediaType(res.contentType()))
                .contentLength(res.sizeBytes())
                .body(new InputStreamResource(java.nio.file.Files.newInputStream(res.file())));
    }

    @DeleteMapping("/documents/{docId}")
    public ResponseEntity<Void> deleteDocument(@PathVariable String docId, Authentication auth) {
        policyService.deleteDocument(docId, user(auth));
        return ResponseEntity.noContent().build();
    }

    private User user(Authentication auth) {
        return (User) auth.getPrincipal();
    }
}
