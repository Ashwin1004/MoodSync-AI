package com.moodsync.backend.config;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

@Validated
@ConfigurationProperties(prefix = "python.engine")
public class PythonEngineProperties {

    @NotBlank(message = "python.engine.base-url must not be blank")
    private String baseUrl = "http://127.0.0.1:8089";

    @Min(value = 500, message = "python.engine.timeout-ms must be at least 500 ms")
    private long timeoutMs = 5000;

    @Min(value = 1000, message = "python.engine.stream-timeout-ms must be at least 1000 ms")
    private long streamTimeoutMs = 120000;

    public String getBaseUrl() {
        return baseUrl;
    }

    public void setBaseUrl(String baseUrl) {
        this.baseUrl = baseUrl;
    }

    public long getTimeoutMs() {
        return timeoutMs;
    }

    public void setTimeoutMs(long timeoutMs) {
        this.timeoutMs = timeoutMs;
    }

    public long getStreamTimeoutMs() {
        return streamTimeoutMs;
    }

    public void setStreamTimeoutMs(long streamTimeoutMs) {
        this.streamTimeoutMs = streamTimeoutMs;
    }
}
