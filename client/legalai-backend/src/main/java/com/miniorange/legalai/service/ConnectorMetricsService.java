package com.miniorange.legalai.service;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.stereotype.Service;

import java.util.concurrent.TimeUnit;

/**
 * Records connector sync metrics using Micrometer.
 * Exposed via Spring Boot Actuator at /actuator/metrics.
 */
@Service
public class ConnectorMetricsService {

    private final MeterRegistry meterRegistry;

    public ConnectorMetricsService(MeterRegistry meterRegistry) {
        this.meterRegistry = meterRegistry;
    }

    public void recordIndexed(String connectorType) {
        Counter.builder("connector.documents.indexed")
                .tag("type", connectorType)
                .register(meterRegistry)
                .increment();
    }

    public void recordSkip(String connectorType, String reason) {
        Counter.builder("connector.documents.skipped")
                .tag("type", connectorType)
                .tag("reason", reason)
                .register(meterRegistry)
                .increment();
    }

    public void recordFailed(String connectorType) {
        Counter.builder("connector.documents.failed")
                .tag("type", connectorType)
                .register(meterRegistry)
                .increment();
    }

    public void recordDeindexed(String connectorType) {
        Counter.builder("connector.documents.deindexed")
                .tag("type", connectorType)
                .register(meterRegistry)
                .increment();
    }

    public void recordSyncDuration(String connectorType, long durationMs) {
        Timer.builder("connector.sync.duration")
                .tag("type", connectorType)
                .register(meterRegistry)
                .record(durationMs, TimeUnit.MILLISECONDS);
    }

    public void recordIndexLatency(String connectorType, long durationMs) {
        Timer.builder("connector.index.latency")
                .tag("type", connectorType)
                .register(meterRegistry)
                .record(durationMs, TimeUnit.MILLISECONDS);
    }
}
