package com.miniorange.legalai.normalization;

import com.miniorange.legalai.storage.StorageService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;

/**
 * Orchestrates parallel normalization of mixed inputs.
 *
 * Flow:
 *   1. Save any uploaded files to StorageService (sequential — must finish before normalization)
 *   2. Dispatch one CompletableFuture per input to the virtual-thread pool
 *   3. CompletableFuture.allOf() — wait for ALL inputs to finish
 *   4. Return assembled List<NormalizedInput> to the caller
 */
@Service
public class NormalizationService {

    private static final Logger log = LoggerFactory.getLogger(NormalizationService.class);

    private final List<InputNormalizer> normalizers;
    private final StorageService storageService;
    private final ExecutorService executor;

    public NormalizationService(List<InputNormalizer> normalizers,
                                StorageService storageService,
                                @Qualifier("normalizationExecutor") ExecutorService executor) {
        this.normalizers    = normalizers;
        this.storageService = storageService;
        this.executor       = executor;
    }

    /**
     * Normalize a plain text query.
     */
    public List<NormalizedInput> normalizeText(String query) {
        return normalize(List.of(RawInput.builder()
                .type(RawInput.Type.TEXT)
                .text(query)
                .build()));
    }

    /**
     * Normalize a mixed set of inputs in parallel.
     * Files must already be stored; pass the storageKey in RawInput.
     */
    public List<NormalizedInput> normalize(List<RawInput> rawInputs) {
        if (rawInputs == null || rawInputs.isEmpty()) return List.of();

        List<CompletableFuture<NormalizedInput>> futures = rawInputs.stream()
                .map(raw -> CompletableFuture.supplyAsync(() -> {
                    InputNormalizer normalizer = resolveNormalizer(raw.getType());
                    log.debug("Normalizing {} input: {}", raw.getType(), raw.getStorageKey());
                    return normalizer.normalize(raw);
                }, executor))
                .toList();

        CompletableFuture.allOf(futures.toArray(new CompletableFuture[0])).join();

        return futures.stream()
                .map(CompletableFuture::join)
                .toList();
    }

    /**
     * Convenience: store files first, then normalize everything.
     * @param namespace  tenant ID or user ID
     * @param query      the user's text query (always present)
     * @param documents  uploaded document files (PDF, DOCX, etc.)
     * @param images     uploaded image files
     * @param urls       URLs to scrape
     */
    public List<NormalizedInput> normalizeAll(String namespace,
                                              String query,
                                              List<MultipartFile> documents,
                                              List<MultipartFile> images,
                                              List<String> urls) {
        List<RawInput> rawInputs = new ArrayList<>();

        // Text query is always present
        if (query != null && !query.isBlank()) {
            rawInputs.add(RawInput.builder()
                    .type(RawInput.Type.TEXT)
                    .text(query)
                    .build());
        }

        // Store documents then queue for normalization
        if (documents != null) {
            for (MultipartFile file : documents) {
                if (file == null || file.isEmpty()) continue;
                try {
                    String key = storageService.store(namespace, "documents", file);
                    rawInputs.add(RawInput.builder()
                            .type(RawInput.Type.DOCUMENT)
                            .file(file)
                            .storageKey(key)
                            .build());
                } catch (Exception e) {
                    log.error("Failed to store document {}: {}", file.getOriginalFilename(), e.getMessage());
                }
            }
        }

        // Store images then queue for Python vision
        if (images != null) {
            for (MultipartFile file : images) {
                if (file == null || file.isEmpty()) continue;
                try {
                    String key = storageService.store(namespace, "images", file);
                    rawInputs.add(RawInput.builder()
                            .type(RawInput.Type.IMAGE)
                            .file(file)
                            .storageKey(key)
                            .build());
                } catch (Exception e) {
                    log.error("Failed to store image {}: {}", file.getOriginalFilename(), e.getMessage());
                }
            }
        }

        // Queue URLs for scraping
        if (urls != null) {
            for (String url : urls) {
                if (url == null || url.isBlank()) continue;
                rawInputs.add(RawInput.builder()
                        .type(RawInput.Type.URL)
                        .url(url)
                        .build());
            }
        }

        return normalize(rawInputs);
    }

    private InputNormalizer resolveNormalizer(RawInput.Type type) {
        return normalizers.stream()
                .filter(n -> n.supports(type))
                .findFirst()
                .orElseThrow(() -> new IllegalArgumentException("No normalizer for type: " + type));
    }
}
