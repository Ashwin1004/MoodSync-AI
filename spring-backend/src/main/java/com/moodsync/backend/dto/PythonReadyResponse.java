package com.moodsync.backend.dto;

import java.util.Map;

public record PythonReadyResponse(
        boolean ready,
        Map<String, Boolean> checks
) {
}
