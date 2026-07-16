package com.miniorange.legalai.normalization;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.HashMap;
import java.util.Map;

/**
 * Scrapes a URL with Jsoup and extracts clean body text.
 * Handles government legislation sites, case law portals, news, etc.
 */
@Component
public class UrlNormalizer implements InputNormalizer {

    private static final Logger log = LoggerFactory.getLogger(UrlNormalizer.class);
    private static final int TIMEOUT_MS = 15_000;

    @Override
    public boolean supports(RawInput.Type type) {
        return type == RawInput.Type.URL;
    }

    @Override
    public NormalizedInput normalize(RawInput raw) {
        String url = raw.getUrl();
        try {
            Document doc = Jsoup.connect(url)
                    .timeout(TIMEOUT_MS)
                    .userAgent("NyayaAI/1.0 (legal research bot)")
                    .followRedirects(true)
                    .get();

            String title = doc.title();
            String text  = doc.body().text();

            Map<String, Object> meta = new HashMap<>();
            meta.put("pageTitle",    title);
            meta.put("charCount",    text.length());
            meta.put("scrapedAt",    java.time.Instant.now().toString());

            return NormalizedInput.builder()
                    .type(NormalizedInput.Type.URL)
                    .extractedText(text)
                    .sourceName(url)
                    .metadata(meta)
                    .build();

        } catch (Exception e) {
            log.warn("URL scrape failed for {}: {}", url, e.getMessage());
            return NormalizedInput.builder()
                    .type(NormalizedInput.Type.URL)
                    .extractedText("")
                    .sourceName(url)
                    .metadata(Map.of("error", e.getMessage()))
                    .build();
        }
    }
}
