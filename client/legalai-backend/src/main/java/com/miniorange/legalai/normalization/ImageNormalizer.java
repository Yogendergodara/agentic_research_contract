package com.miniorange.legalai.normalization;

import com.miniorange.legalai.storage.StorageService;
import org.springframework.stereotype.Component;

import java.util.Map;

/**
 * Image normalizer — stores the file and passes the storage reference to Python.
 * Python's vision model handles OCR and visual understanding; Java stays thin.
 */
@Component
public class ImageNormalizer implements InputNormalizer {

    private final StorageService storageService;

    public ImageNormalizer(StorageService storageService) {
        this.storageService = storageService;
    }

    @Override
    public boolean supports(RawInput.Type type) {
        return type == RawInput.Type.IMAGE;
    }

    @Override
    public NormalizedInput normalize(RawInput raw) {
        String storageKey = raw.getStorageKey();
        String fileName   = raw.getFile() != null ? raw.getFile().getOriginalFilename() : "image";
        String mimeType   = raw.getFile() != null ? raw.getFile().getContentType() : "image/unknown";
        long   sizeBytes  = raw.getFile() != null ? raw.getFile().getSize() : 0;

        // No text extraction — Python's vision model will process this
        return NormalizedInput.builder()
                .type(NormalizedInput.Type.IMAGE)
                .extractedText(null)
                .storageKey(storageKey)
                .storageUrl(storageService.toUrl(storageKey))
                .mimeType(mimeType)
                .sourceName(fileName)
                .metadata(Map.of(
                        "sizeBytes", sizeBytes,
                        "processingHint", "vision-model-required"
                ))
                .build();
    }
}
