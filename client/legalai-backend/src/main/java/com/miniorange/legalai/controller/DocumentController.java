package com.miniorange.legalai.controller;

import com.miniorange.legalai.dto.request.CompareRequest;
import com.miniorange.legalai.dto.response.*;
import com.miniorange.legalai.entity.Document;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.service.DocumentService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;

@RestController
@RequestMapping("/documents")
public class DocumentController {

    private final DocumentService documentService;

    public DocumentController(DocumentService documentService) {
        this.documentService = documentService;
    }

    @PostMapping(value = "/upload", consumes = "multipart/form-data")
    public ResponseEntity<DocumentUploadResponse> upload(
            @RequestPart("file") MultipartFile file,
            @AuthenticationPrincipal User user) throws IOException {
        Document doc = documentService.upload(file, user);
        return ResponseEntity.status(201).body(
                new DocumentUploadResponse(doc.getId(), doc.getStatus(), doc.getName(), doc.getSizeBytes())
        );
    }

    @GetMapping("/{id}/status")
    public ResponseEntity<DocumentStatusResponse> getStatus(
            @PathVariable String id,
            @AuthenticationPrincipal User user) {
        Document doc = documentService.getByIdAndOwner(id, user);
        return ResponseEntity.ok(new DocumentStatusResponse(doc.getStatus(), 100));
    }

    @GetMapping("/{id}/metadata")
    public ResponseEntity<DocumentMetadataResponse> getMetadata(
            @PathVariable String id,
            @AuthenticationPrincipal User user) {
        Document doc = documentService.getByIdAndOwner(id, user);
        DocumentMetadataResponse resp = new DocumentMetadataResponse();
        resp.setId(doc.getId());
        resp.setName(doc.getName());
        resp.setSizeBytes(doc.getSizeBytes());
        resp.setStatus(doc.getStatus());
        resp.setPages(doc.getPages());
        resp.setType(doc.getContentType());

        DocumentMetadataResponse.DocMetadata meta = new DocumentMetadataResponse.DocMetadata();
        meta.setParties(doc.getParties());
        meta.setEffectiveDate(doc.getEffectiveDate());
        meta.setGoverningLaw(doc.getGoverningLaw());
        meta.setTerm(doc.getTerm());
        meta.setLiabilityCap(doc.getLiabilityCap());
        meta.setJurisdiction(doc.getJurisdiction());
        resp.setMetadata(meta);

        return ResponseEntity.ok(resp);
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> delete(
            @PathVariable String id,
            @AuthenticationPrincipal User user) {
        documentService.delete(id, user);
        return ResponseEntity.noContent().build();
    }

    /**
     * No document-diff capability exists anywhere in the pipeline (review_agent,
     * document_core, legal_ai_platform) — only contract-section-vs-policy
     * comparison, which is a different operation. Returning fabricated static
     * deltas here would be worse than an honest "not implemented": callers can
     * detect and handle 501, they can't detect a lie that looks like a result.
     * Not currently called from the frontend (no wired button as of 2026-07-15).
     */
    @PostMapping("/compare")
    public ResponseEntity<ErrorResponse> compare(
            @RequestBody CompareRequest body,
            @AuthenticationPrincipal User user) {
        documentService.getByIdAndOwner(body.getDocumentIdA(), user);
        documentService.getByIdAndOwner(body.getDocumentIdB(), user);
        return ResponseEntity.status(HttpStatus.NOT_IMPLEMENTED)
                .body(new ErrorResponse(501, "Document comparison is not yet available."));
    }
}
