package com.miniorange.legalai.service;

import com.miniorange.legalai.dto.ExtractionResult;
import com.miniorange.legalai.entity.Document;
import com.miniorange.legalai.entity.enums.DocStatus;
import com.miniorange.legalai.repository.DocumentRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.util.Optional;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Extracts contract metadata (parties, dates, governing law, term, liability cap)
 * from document text using regex heuristics. Runs asynchronously on a virtual thread
 * and flips the Document status to READY when done.
 */
@Service
public class ContractExtractionService {

    private static final Logger log = LoggerFactory.getLogger(ContractExtractionService.class);

    private static final String DATE_RX =
            "(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)" +
            "\\s+\\d{1,2},?\\s+\\d{4}|\\d{1,2}[/-]\\d{1,2}[/-]\\d{2,4}|\\d{4}-\\d{2}-\\d{2})";

    private static final Pattern EFFECTIVE_DATE = Pattern.compile(
            "(?:effective(?:\\s+as\\s+of)?|dated(?:\\s+as\\s+of)?|entered\\s+into\\s+as\\s+of" +
            "|made\\s+(?:and\\s+entered\\s+into\\s+)?(?:effective\\s+)?as\\s+of)\\s*:?\\s*(" + DATE_RX + ")",
            Pattern.CASE_INSENSITIVE);

    private static final Pattern DATE_FALLBACK = Pattern.compile(DATE_RX, Pattern.CASE_INSENSITIVE);

    private static final Pattern PARTIES_BETWEEN = Pattern.compile(
            "by\\s+and\\s+between\\s+(.{10,250})(?=,\\s*a\\s+|\\s*\\(\")",
            Pattern.CASE_INSENSITIVE | Pattern.DOTALL);

    private static final Pattern PARTIES_HEADER = Pattern.compile(
            "^BETWEEN:?\\s+([A-Z][^\\n]{5,100})",
            Pattern.MULTILINE);

    private static final Pattern GOVERNING_LAW = Pattern.compile(
            "(?:governed\\s+by(?:\\s+and\\s+construed\\s+in\\s+accordance\\s+with)?\\s+the\\s+laws\\s+of" +
            "|construed\\s+in\\s+accordance\\s+with\\s+the\\s+laws\\s+of)" +
            "(?:\\s+the\\s+State\\s+of)?\\s+([A-Z][a-zA-Z\\s]{2,40}?)(?:[,.]|\\s+without|\\s+and)",
            Pattern.CASE_INSENSITIVE);

    private static final Pattern TERM = Pattern.compile(
            "(?:(?:initial\\s+)?[Tt]erm\\s+(?:of\\s+this\\s+[Aa]greement\\s+)?(?:shall\\s+be|is|will\\s+be)\\s+" +
            "|[Ff]or\\s+a\\s+(?:period|term)\\s+of\\s+)([^.]{3,80})",
            Pattern.CASE_INSENSITIVE);

    private static final Pattern LIABILITY_CAP = Pattern.compile(
            "(?:shall\\s+not\\s+exceed|maximum\\s+(?:aggregate\\s+)?liability" +
            "(?:\\s+shall\\s+(?:not\\s+exceed|be\\s+limited\\s+to))?|limited\\s+to)" +
            "\\s+(?:the\\s+(?:total|aggregate)\\s+)?(?:amount\\s+)?(?:of\\s+)?\\$?([\\d,]+(?:\\.\\d{2})?)",
            Pattern.CASE_INSENSITIVE);

    private final DocumentExtractionService extractionService;
    private final DocumentRepository documentRepository;
    private final ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();

    public ContractExtractionService(DocumentExtractionService extractionService,
                                     DocumentRepository documentRepository) {
        this.extractionService = extractionService;
        this.documentRepository = documentRepository;
    }

    /**
     * Submits extraction to a virtual thread. The document status will be set to
     * READY (or left as PROCESSING if the entity was already re-fetched) when done.
     */
    public void extractAsync(Document document, byte[] content, String contentType, String filename) {
        String docId = document.getId();
        executor.submit(() -> {
            try {
                ExtractionResult result = extractionService.extract(content, contentType, filename);
                Document fresh = documentRepository.findById(docId).orElse(document);
                if (result.isSuccess() && result.getText() != null && !result.getText().isBlank()) {
                    populate(fresh, result);
                } else {
                    log.warn("Extraction failed for doc {}: {}", docId, result.getErrorMessage());
                }
                fresh.setStatus(DocStatus.READY);
                documentRepository.save(fresh);
                log.info("Contract extraction complete for doc {}", docId);
            } catch (Exception e) {
                log.error("Contract extraction error for doc {}: {}", docId, e.getMessage(), e);
                documentRepository.findById(docId).ifPresent(d -> {
                    d.setStatus(DocStatus.READY);
                    documentRepository.save(d);
                });
            }
        });
    }

    // ── Field extraction ──────────────────────────────────────────────────────

    private void populate(Document doc, ExtractionResult result) {
        String text = result.getText();
        String header = text.substring(0, Math.min(text.length(), 5000));

        if (result.getPageCount() > 0) doc.setPages(result.getPageCount());

        extractEffectiveDate(header).ifPresent(doc::setEffectiveDate);
        extractParties(header).ifPresent(doc::setParties);
        extractGoverningLaw(text).ifPresent(v -> {
            doc.setGoverningLaw(v);
            if (doc.getJurisdiction() == null) doc.setJurisdiction(v);
        });
        extractTerm(text).ifPresent(doc::setTerm);
        extractLiabilityCap(text).ifPresent(doc::setLiabilityCap);
    }

    private Optional<String> extractEffectiveDate(String text) {
        Matcher m = EFFECTIVE_DATE.matcher(text);
        if (m.find()) return Optional.of(m.group(1).trim());
        // Fallback: first date in the opening text
        Matcher fb = DATE_FALLBACK.matcher(text.substring(0, Math.min(text.length(), 1000)));
        if (fb.find()) return Optional.of(fb.group().trim());
        return Optional.empty();
    }

    private Optional<String> extractParties(String text) {
        Matcher m1 = PARTIES_BETWEEN.matcher(text);
        if (m1.find()) return Optional.of(clip(m1.group(1).trim(), 200));
        Matcher m2 = PARTIES_HEADER.matcher(text);
        if (m2.find()) return Optional.of(clip(m2.group(1).trim(), 200));
        return Optional.empty();
    }

    private Optional<String> extractGoverningLaw(String text) {
        Matcher m = GOVERNING_LAW.matcher(text);
        if (m.find()) return Optional.of(m.group(1).trim());
        return Optional.empty();
    }

    private Optional<String> extractTerm(String text) {
        Matcher m = TERM.matcher(text);
        if (m.find()) return Optional.of(clip(m.group(1).trim(), 100));
        return Optional.empty();
    }

    private Optional<String> extractLiabilityCap(String text) {
        Matcher m = LIABILITY_CAP.matcher(text);
        if (m.find()) return Optional.of("$" + m.group(1));
        return Optional.empty();
    }

    private String clip(String s, int max) {
        return s.length() > max ? s.substring(0, max).trim() : s;
    }
}
