package com.miniorange.legalai.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableAsync;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@Configuration
@EnableAsync
@org.springframework.scheduling.annotation.EnableScheduling
public class AsyncConfig {

    /** Virtual-thread executor for normalization — one thread per input, zero blocking overhead. */
    @Bean(name = "normalizationExecutor", destroyMethod = "shutdown")
    public ExecutorService normalizationExecutor() {
        return Executors.newVirtualThreadPerTaskExecutor();
    }

    /** Separate pool for SSE streaming so normalisation work never blocks response threads. */
    @Bean(name = "streamingExecutor", destroyMethod = "shutdown")
    public ExecutorService streamingExecutor() {
        return Executors.newVirtualThreadPerTaskExecutor();
    }

    /** Virtual-thread pool for background connector sync jobs. */
    @Bean(name = "syncExecutor", destroyMethod = "shutdown")
    public ExecutorService syncExecutor() {
        return Executors.newVirtualThreadPerTaskExecutor();
    }
}
