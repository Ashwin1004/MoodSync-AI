package com.moodsync.backend.exception;

import com.moodsync.backend.dto.ApiErrorResponse;
import org.springframework.http.HttpStatusCode;

public class UpstreamApiException extends RuntimeException {

    private final HttpStatusCode statusCode;
    private final ApiErrorResponse errorResponse;

    public UpstreamApiException(HttpStatusCode statusCode, ApiErrorResponse errorResponse) {
        super(errorResponse != null && errorResponse.error() != null
                ? errorResponse.error().message()
                : "Upstream Python engine returned HTTP " + statusCode.value());
        this.statusCode = statusCode;
        this.errorResponse = errorResponse;
    }

    public HttpStatusCode getStatusCode() {
        return statusCode;
    }

    public ApiErrorResponse getErrorResponse() {
        return errorResponse;
    }
}
