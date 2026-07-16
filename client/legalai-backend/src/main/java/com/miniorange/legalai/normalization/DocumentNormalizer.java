package com.miniorange.legalai.normalization;

import com.miniorange.legalai.storage.StorageService;
import org.apache.tika.metadata.Metadata;
import org.apache.tika.parser.AutoDetectParser;
import org.apache.tika.parser.ParseContext;
import org.apache.tika.sax.BodyContentHandler;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;

/**
 * Extracts plain text from any document format (PDF, DOCX, XLSX, PPTX, TXT, HTML…)
 * using Apache Tika's AutoDetectParser. Runs in a virtual thread.
 */
@Component
public class DocumentNormalizer implements InputNormalizer {

    private static final Logger log = LoggerFactory.getLogger(DocumentNormalizer.class);
    private static final int MAX_CHARS = 500_000; // ~375k tokens — enough for large contracts

    private final StorageService storageService;

    public DocumentNormalizer(StorageService storageService) {
        this.storageService = storageService;
    }

    @Override
    public boolean supports(RawInput.Type type) {
        return type == RawInput.Type.DOCUMENT;
    }

    @Override
    public NormalizedInput normalize(RawInput raw) {
        String storageKey = raw.getStorageKey();
        String fileName   = raw.getFile() != null ? raw.getFile().getOriginalFilename() : storageKey;
        String mimeType   = raw.getFile() != null ? raw.getFile().getContentType() : "application/octet-stream";

        try (InputStream in = storageService.load(storageKey)) {
            AutoDetectParser parser  = new AutoDetectParser();
            BodyContentHandler handler = new BodyContentHandler(MAX_CHARS);
            Metadata metadata        = new Metadata();
            ParseContext context      = new ParseContext();

            parser.parse(in, handler, metadata, context);
            String text = handler.toString().strip();

            Map<String, Object> meta = new HashMap<>();
            meta.put("pageCount",    safeGet(metadata, "xmpTPg:NPages"));
            meta.put("author",       safeGet(metadata, "dc:creator"));
            meta.put("title",        safeGet(metadata, "dc:title"));
            meta.put("contentType",  safeGet(metadata, "Content-Type"));
            meta.put("charCount",    text.length());

            return NormalizedInput.builder()
                    .type(NormalizedInput.Type.DOCUMENT)
                    .extractedText(text)
                    .storageKey(storageKey)
                    .storageUrl(storageService.toUrl(storageKey))
                    .mimeType(mimeType)
                    .sourceName(fileName)
                    .metadata(meta)
                    .build();

        } catch (Exception e) {
            log.warn("Tika extraction failed for {}: {}", fileName, e.getMessage());
            return NormalizedInput.builder()
                    .type(NormalizedInput.Type.DOCUMENT)
                    .extractedText("")
                    .storageKey(storageKey)
                    .storageUrl(storageService.toUrl(storageKey))
                    .mimeType(mimeType)
                    .sourceName(fileName)
                    .metadata(Map.of("error", e.getMessage()))
                    .build();
        }
    }

    private String safeGet(Metadata m, String key) {
        String v = m.get(key);
        return v != null ? v : "";
    }
}
