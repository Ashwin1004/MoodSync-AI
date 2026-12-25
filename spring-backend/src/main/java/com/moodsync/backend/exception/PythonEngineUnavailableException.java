package com.moodsync.backend.exception;

public class PythonEngineUnavailableException extends RuntimeException {

    public PythonEngineUnavailableException(String message) {
        super(message);
    }

    public PythonEngineUnavailableException(String message, Throwable cause) {
        super(message, cause);
    }
}
