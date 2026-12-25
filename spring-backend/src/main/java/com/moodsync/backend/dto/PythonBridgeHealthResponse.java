package com.moodsync.backend.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;

public record PythonBridgeHealthResponse(
        @JsonProperty("spring_service") String springService,
        @JsonProperty("python_engine_url") String pythonEngineUrl,
        @JsonProperty("python_health") PythonHealthResponse pythonHealth,
        @JsonProperty("python_ready") PythonReadyResponse pythonReady,
        Instant checkedAt
) {
}
