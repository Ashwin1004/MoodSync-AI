package com.moodsync.backend.controller;

import com.moodsync.backend.dto.BackendHealthResponse;
import com.moodsync.backend.dto.PythonBridgeHealthResponse;
import com.moodsync.backend.dto.PythonReadyResponse;
import com.moodsync.backend.service.HealthService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class HealthController {

    private final HealthService healthService;

    public HealthController(HealthService healthService) {
        this.healthService = healthService;
    }

    @GetMapping({"/health", "/api/v1/health"})
    public BackendHealthResponse getHealth() {
        return healthService.getBackendHealth();
    }

    @GetMapping({"/ready", "/api/v1/ready"})
    public ResponseEntity<PythonReadyResponse> getReadiness() {
        PythonReadyResponse readiness = healthService.getReadiness();
        HttpStatus status = readiness.ready() ? HttpStatus.OK : HttpStatus.SERVICE_UNAVAILABLE;
        return ResponseEntity.status(status).body(readiness);
    }

    @GetMapping("/api/v1/health/python")
    public PythonBridgeHealthResponse getPythonEngineHealth() {
        return healthService.verifyPythonEngineHealth();
    }
}
