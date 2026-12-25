package com.moodsync.backend.dto;

public record PythonHealthResponse(
        String status,
        String service,
        String version
) {
}
