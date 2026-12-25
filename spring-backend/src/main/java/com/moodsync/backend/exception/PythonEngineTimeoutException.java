package com.moodsync.backend.exception;

public class PythonEngineTimeoutException extends RuntimeException {

    public PythonEngineTimeoutException(String message) {
        super(message);
    }

    public PythonEngineTimeoutException(String message, Throwable cause) {
        super(message, cause);
    }
}
