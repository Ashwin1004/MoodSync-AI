package com.moodsync.backend.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;

public record BackendHealthResponse(
        String status,
        String service,
        String version,
        int port,
        @JsonProperty("python_engine_url") String pythonEngineUrl,
        @JsonProperty("python_engine_reachable") boolean pythonEngineReachable,
        @JsonProperty("python_engine_status") String pythonEngineStatus,
        Instant timestamp
) {
}
