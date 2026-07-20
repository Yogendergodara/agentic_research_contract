package com.miniorange.legalai.controller;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockMultipartFile;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ChatAttachmentMarkerTest {

    @Test
    void ensureAttachedMarkers_appendsFilenameWhenMissing() {
        var file = new MockMultipartFile(
                "documents", "nda_mutual.txt", "text/plain", "hello".getBytes());
        String out = ChatController.ensureAttachedMarkers("review this contract", List.of(file));
        assertTrue(out.endsWith("[Attached: nda_mutual.txt]"));
        assertTrue(out.startsWith("review this contract"));
    }

    @Test
    void ensureAttachedMarkers_isIdempotent() {
        var file = new MockMultipartFile(
                "documents", "nda_mutual.txt", "text/plain", "hello".getBytes());
        String already = "review this contract\n[Attached: nda_mutual.txt]";
        String out = ChatController.ensureAttachedMarkers(already, List.of(file));
        assertEquals(already, out);
        assertEquals(1, out.split("\\[Attached:", -1).length - 1);
    }

    @Test
    void stripAttachedMarkers_removesTrailingMarkers() {
        String raw = "Do a full compliance review.\n[Attached: nda_mutual.txt]";
        assertEquals("Do a full compliance review.", ChatController.stripAttachedMarkers(raw));
        assertFalse(ChatController.stripAttachedMarkers(raw).contains("[Attached:"));
    }
}
