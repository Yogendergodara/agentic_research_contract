package com.miniorange.legalai.util;

import org.apache.tika.Tika;

import java.util.Set;

/**
 * Real (magic-byte) content-type validation for uploads.
 *
 * The client-supplied multipart Content-Type header is trivially spoofable
 * (upload anything, claim it's a PDF) and was previously the ONLY gate on both
 * the policy-library and contract upload paths — the file was written to disk
 * unconditionally, and a real type mismatch only surfaced later as a silent
 * extraction failure. This sniffs the actual bytes via Tika before the file
 * is ever persisted.
 */
public final class FileTypeValidator {

    private FileTypeValidator() {}

    public static final Set<String> ALLOWED_TYPES = Set.of(
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/msword",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "text/plain",
            "text/html"
    );

    private static final Tika TIKA = new Tika();

    /**
     * @return the Tika-detected (authoritative) MIME type if it's in the allowed
     *         set, or {@code null} if the actual file content is not an allowed type
     *         — regardless of what Content-Type the client claimed.
     */
    public static String detectAllowedType(byte[] content) {
        String detected = TIKA.detect(content);
        String base = detected == null ? "" : detected.split(";")[0].trim().toLowerCase();
        return ALLOWED_TYPES.contains(base) ? base : null;
    }
}
