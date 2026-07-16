package com.miniorange.legalai.service;

import com.miniorange.legalai.dto.ExtractionResult;
import org.apache.tika.metadata.Metadata;
import org.apache.tika.parser.AutoDetectParser;
import org.apache.tika.parser.ParseContext;
import org.apache.tika.sax.BodyContentHandler;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.io.ByteArrayInputStream;
import java.util.Set;

/**
 * Dedicated extraction service for connector content.
 * Binary files (PDF, DOCX, PPTX, etc.) → Apache Tika.
 * HTML / Confluence Storage Format → jsoup.
 */
@Service
public class DocumentExtractionService {

    private static final Logger log = LoggerFactory.getLogger(DocumentExtractionService.class);
    private static final int MAX_CHARS = 500_000;

    private static final Set<String> HTML_TYPES = Set.of(
            "text/html", "application/xhtml+xml",
            "text/x-confluence-storage", "application/x-confluence-storage"
    );

    private static final Set<String> SUPPORTED_BINARY_TYPES = Set.of(
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/msword",
            "application/vnd.ms-powerpoint",
            "application/vnd.ms-excel",
            "text/plain",
            "application/rtf",
            "application/vnd.oasis.opendocument.text"
    );

    public boolean isEligible(String contentType, long sizeBytes, int maxSizeMb) {
        if (sizeBytes > (long) maxSizeMb * 1024 * 1024) return false;
        if (contentType == null) return false;
        String baseType = contentType.split(";")[0].trim().toLowerCase();
        return SUPPORTED_BINARY_TYPES.contains(baseType) || HTML_TYPES.contains(baseType);
    }

    public ExtractionResult extract(byte[] content, String contentType, String filename) {
        if (content == null || content.length == 0) {
            return ExtractionResult.builder().success(false).text("").errorMessage("Empty content").build();
        }

        String baseType = contentType != null ? contentType.split(";")[0].trim().toLowerCase() : "";

        if (HTML_TYPES.contains(baseType)) {
            return extractHtml(content, filename);
        }
        return extractBinary(content, contentType, filename);
    }

    private ExtractionResult extractHtml(byte[] content, String filename) {
        try {
            Document doc = Jsoup.parse(new String(content));
            String text = doc.body().text().strip();
            int words = text.isBlank() ? 0 : text.split("\\s+").length;
            return ExtractionResult.builder()
                    .success(true)
                    .text(text)
                    .wordCount(words)
                    .title(doc.title())
                    .build();
        } catch (Exception e) {
            log.warn("jsoup extraction failed for {}: {}", filename, e.getMessage());
            return ExtractionResult.builder().success(false).text("").errorMessage(e.getMessage()).build();
        }
    }

    private ExtractionResult extractBinary(byte[] content, String contentType, String filename) {
        try {
            AutoDetectParser parser = new AutoDetectParser();
            BodyContentHandler handler = new BodyContentHandler(MAX_CHARS);
            Metadata metadata = new Metadata();
            ParseContext context = new ParseContext();

            parser.parse(new ByteArrayInputStream(content), handler, metadata, context);
            String text = handler.toString().strip();
            int words = text.isBlank() ? 0 : text.split("\\s+").length;

            String pages = metadata.get("xmpTPg:NPages");
            int pageCount = pages != null ? Integer.parseInt(pages) : 0;

            return ExtractionResult.builder()
                    .success(true)
                    .text(text)
                    .wordCount(words)
                    .pageCount(pageCount)
                    .author(safeGet(metadata, "dc:creator"))
                    .title(safeGet(metadata, "dc:title"))
                    .build();
        } catch (Exception e) {
            log.warn("Tika extraction failed for {}: {}", filename, e.getMessage());
            return ExtractionResult.builder().success(false).text("").errorMessage(e.getMessage()).build();
        }
    }

    private String safeGet(Metadata m, String key) {
        String v = m.get(key);
        return v != null ? v : "";
    }
}
