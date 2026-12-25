package com.moodsync.backend.dto;

public record ApiErrorResponse(ErrorDetail error) {

    public record ErrorDetail(
            String code,
            String message,
            boolean retryable,
            Object details
    ) {
    }
}
