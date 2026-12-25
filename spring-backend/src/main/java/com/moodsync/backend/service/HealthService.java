package com.moodsync.backend.service;

import com.moodsync.backend.client.PythonEngineClient;
import com.moodsync.backend.config.PythonEngineProperties;
import com.moodsync.backend.dto.BackendHealthResponse;
import com.moodsync.backend.dto.PythonBridgeHealthResponse;
import com.moodsync.backend.dto.PythonHealthResponse;
import com.moodsync.backend.dto.PythonReadyResponse;
import com.moodsync.backend.exception.PythonEngineUnavailableException;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

@Service
public class HealthService {

    private final PythonEngineClient pythonEngineClient;
    private final PythonEngineProperties properties;
    private final int serverPort;
    private final String appVersion;

    public HealthService(
            PythonEngineClient pythonEngineClient,
            PythonEngineProperties properties,
            @Value("${server.port:8090}") int serverPort,
            @Value("${info.app.version:0.1.0-SNAPSHOT}") String appVersion) {
        this.pythonEngineClient = pythonEngineClient;
        this.properties = properties;
        this.serverPort = serverPort;
        this.appVersion = appVersion;
    }

    public BackendHealthResponse getBackendHealth() {
        boolean reachable = false;
        String pythonStatus = "unreachable";
        try {
            PythonHealthResponse pyHealth = pythonEngineClient.fetchHealth();
            reachable = true;
            pythonStatus = pyHealth.status() + " (" + pyHealth.service() + " v" + pyHealth.version() + ")";
        } catch (PythonEngineUnavailableException ex) {
            pythonStatus = "unreachable";
        }

        return new BackendHealthResponse(
                "ok",
                "moodsync-spring-backend",
                appVersion,
                serverPort,
                properties.getBaseUrl(),
                reachable,
                pythonStatus,
                Instant.now()
        );
    }

    public PythonBridgeHealthResponse verifyPythonEngineHealth() {
        PythonHealthResponse pyHealth = pythonEngineClient.fetchHealth();
        PythonReadyResponse pyReady = pythonEngineClient.fetchReady();
        return new PythonBridgeHealthResponse(
                "moodsync-spring-backend",
                properties.getBaseUrl(),
                pyHealth,
                pyReady,
                Instant.now()
        );
    }

    public PythonReadyResponse getReadiness() {
        Map<String, Boolean> checks = new LinkedHashMap<>();
        checks.put("spring_backend", true);

        try {
            PythonReadyResponse pyReady = pythonEngineClient.fetchReady();
            checks.put("python_engine_reachable", true);
            if (pyReady.checks() != null) {
                checks.put("python_database", Boolean.TRUE.equals(pyReady.checks().get("database")));
                checks.put("python_storage", Boolean.TRUE.equals(pyReady.checks().get("storage")));
            }
            boolean overallReady = pyReady.ready();
            return new PythonReadyResponse(overallReady, checks);
        } catch (PythonEngineUnavailableException ex) {
            checks.put("python_engine_reachable", false);
            checks.put("python_database", false);
            checks.put("python_storage", false);
            return new PythonReadyResponse(false, checks);
        }
    }
}
