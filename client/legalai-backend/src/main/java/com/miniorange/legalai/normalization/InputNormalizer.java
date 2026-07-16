package com.miniorange.legalai.normalization;

/**
 * Strategy interface — one implementation per input type.
 * NormalizationService picks the right one and runs all in parallel.
 */
public interface InputNormalizer {

    boolean supports(RawInput.Type type);

    /**
     * Normalize a single raw input into a structured NormalizedInput.
     * Runs in a virtual thread — may do I/O (disk, network).
     */
    NormalizedInput normalize(RawInput raw);
}
