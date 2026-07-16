package com.miniorange.legalai.service;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Tracks query counts for unauthenticated (guest) users keyed by client IP.
 * In-memory only — counts reset on server restart. Replace with Redis for production.
 */
@Service
public class GuestRateLimitService {

    private static final int DEFAULT_LIMIT = 5;

    @Value("${guest.query.limit:" + DEFAULT_LIMIT + "}")
    private int limit;

    private final ConcurrentHashMap<String, AtomicInteger> counters = new ConcurrentHashMap<>();

    /**
     * Increments the query count for the given IP and returns whether the request is allowed.
     * Returns false once the limit has been reached.
     */
    public boolean tryConsume(String ip) {
        AtomicInteger count = counters.computeIfAbsent(ip, k -> new AtomicInteger(0));
        return count.incrementAndGet() <= limit;
    }

    public int getCount(String ip) {
        AtomicInteger count = counters.get(ip);
        return count == null ? 0 : count.get();
    }
}
