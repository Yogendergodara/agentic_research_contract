package com.miniorange.legalai.normalization;

import org.springframework.stereotype.Component;

import java.util.Map;

@Component
public class TextNormalizer implements InputNormalizer {

    @Override
    public boolean supports(RawInput.Type type) {
        return type == RawInput.Type.TEXT;
    }

    @Override
    public NormalizedInput normalize(RawInput raw) {
        String text = raw.getText() == null ? "" : raw.getText().strip();
        return NormalizedInput.builder()
                .type(NormalizedInput.Type.TEXT)
                .extractedText(text)
                .sourceName("query")
                .metadata(Map.of("wordCount", countWords(text)))
                .build();
    }

    private int countWords(String text) {
        if (text == null || text.isBlank()) return 0;
        return text.trim().split("\\s+").length;
    }
}
