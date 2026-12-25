package com.moodsync.backend.exception;

import com.moodsync.backend.dto.ApiErrorResponse;
import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.validation.FieldError;
import org.springframework.web.HttpRequestMethodNotSupportedException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.servlet.resource.NoResourceFoundException;

@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(UpstreamApiException.class)
    public ResponseEntity<ApiErrorResponse> handleUpstreamApiException(UpstreamApiException ex) {
        return ResponseEntity.status(ex.getStatusCode()).body(ex.getErrorResponse());
    }

    @ExceptionHandler(PythonEngineUnavailableException.class)
    public ResponseEntity<ApiErrorResponse> handlePythonEngineUnavailable(PythonEngineUnavailableException ex) {
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "PYTHON_ENGINE_UNAVAILABLE",
                        ex.getMessage(),
                        true,
                        null
                )));
    }

    @ExceptionHandler(PythonEngineTimeoutException.class)
    public ResponseEntity<ApiErrorResponse> handlePythonEngineTimeout(PythonEngineTimeoutException ex) {
        return ResponseEntity.status(HttpStatus.GATEWAY_TIMEOUT)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "PYTHON_ENGINE_TIMEOUT",
                        ex.getMessage(),
                        true,
                        null
                )));
    }

    @ExceptionHandler(BadRequestException.class)
    public ResponseEntity<ApiErrorResponse> handleBadRequest(BadRequestException ex) {
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        ex.getCode(),
                        ex.getMessage(),
                        false,
                        null
                )));
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<ApiErrorResponse> handleValidationError(MethodArgumentNotValidException ex) {
        Map<String, String> fieldErrors = new LinkedHashMap<>();
        for (FieldError fieldError : ex.getBindingResult().getFieldErrors()) {
            fieldErrors.put(fieldError.getField(), fieldError.getDefaultMessage());
        }
        return ResponseEntity.status(HttpStatus.UNPROCESSABLE_ENTITY)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "REQUEST_VALIDATION_ERROR",
                        "Request validation failed.",
                        false,
                        fieldErrors
                )));
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<ApiErrorResponse> handleUnreadableBody(HttpMessageNotReadableException ex) {
        return ResponseEntity.status(HttpStatus.UNPROCESSABLE_ENTITY)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "REQUEST_VALIDATION_ERROR",
                        "Request body is missing or malformed JSON.",
                        false,
                        null
                )));
    }

    @ExceptionHandler(NoResourceFoundException.class)
    public ResponseEntity<ApiErrorResponse> handleNotFound(NoResourceFoundException ex) {
        return ResponseEntity.status(HttpStatus.NOT_FOUND)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "NOT_FOUND",
                        "Requested resource was not found.",
                        false,
                        null
                )));
    }

    @ExceptionHandler(HttpRequestMethodNotSupportedException.class)
    public ResponseEntity<ApiErrorResponse> handleMethodNotAllowed(HttpRequestMethodNotSupportedException ex) {
        return ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "METHOD_NOT_ALLOWED",
                        ex.getMessage(),
                        false,
                        null
                )));
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<ApiErrorResponse> handleUnexpectedError(Exception ex) {
        return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
                .body(new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "INTERNAL_SERVER_ERROR",
                        "An unexpected Spring Boot backend error occurred.",
                        true,
                        null
                )));
    }
}
