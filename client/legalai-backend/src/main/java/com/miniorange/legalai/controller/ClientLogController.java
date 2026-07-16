package com.miniorange.legalai.controller;

import jakarta.servlet.http.HttpServletRequest;
import lombok.Getter;
import lombok.Setter;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.concurrent.atomic.AtomicInteger;

/**
 * Receives browser-side error reports so frontend crashes are visible in server
 * logs instead of dying in the user's console. Unauthenticated (errors happen
 * pre-login too); payloads are clipped and rate-limited to prevent log flooding.
 */
@RestController
@RequestMapping("/client-errors")
public class ClientLogController {

    private static final Logger log = LoggerFactory.getLogger("client.errors");

    private static final int MAX_FIELD_CHARS = 4000;
    private static final int MAX_REPORTS_PER_MINUTE = 60;

    private final AtomicInteger windowCount = new AtomicInteger();
    private volatile long windowStartMs = System.currentTimeMillis();

    @PostMapping
    public ResponseEntity<Void> report(@RequestBody ClientErrorReport body, HttpServletRequest request) {
        long now = System.currentTimeMillis();
        if (now - windowStartMs > 60_000) {
            windowStartMs = now;
            windowCount.set(0);
        }
        if (windowCount.incrementAndGet() > MAX_REPORTS_PER_MINUTE) {
            return ResponseEntity.status(429).build();
        }

        log.warn("client-error message={} | url={} | context={} | ua={} | stack={}",
                clip(body.getMessage()),
                clip(body.getUrl()),
                clip(body.getContext()),
                clip(request.getHeader("User-Agent")),
                clip(body.getStack()));
        return ResponseEntity.accepted().build();
    }

    private String clip(String value) {
        if (value == null || value.isBlank()) return "-";
        String oneLine = value.replaceAll("[\\r\\n]+", " \\\\n ");
        return oneLine.length() > MAX_FIELD_CHARS ? oneLine.substring(0, MAX_FIELD_CHARS) + "…" : oneLine;
    }

    @Getter
    @Setter
    public static class ClientErrorReport {
        private String message;
        private String stack;
        private String url;
        private String context;
    }
}
