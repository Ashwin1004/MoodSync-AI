package com.moodsync.backend.controller;

import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.moodsync.backend.dto.BackendHealthResponse;
import com.moodsync.backend.dto.PythonBridgeHealthResponse;
import com.moodsync.backend.dto.PythonHealthResponse;
import com.moodsync.backend.dto.PythonReadyResponse;
import com.moodsync.backend.exception.PythonEngineUnavailableException;
import com.moodsync.backend.service.HealthService;
import java.time.Instant;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(HealthController.class)
class HealthControllerTest {

    @Autowired
    private MockMvc mockMvc;

    @MockitoBean
    private HealthService healthService;

    @Test
    void healthEndpointReturnsOkAndConfiguredPythonUrl() throws Exception {
        when(healthService.getBackendHealth()).thenReturn(new BackendHealthResponse(
                "ok",
                "moodsync-spring-backend",
                "0.1.0-SNAPSHOT",
                8090,
                "http://127.0.0.1:8089",
                true,
                "ok (moodsync-ai v1.0.0)",
                Instant.parse("2026-12-25T11:40:00Z")
        ));

        mockMvc.perform(get("/health"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ok"))
                .andExpect(jsonPath("$.service").value("moodsync-spring-backend"))
                .andExpect(jsonPath("$.port").value(8090))
                .andExpect(jsonPath("$.python_engine_url").value("http://127.0.0.1:8089"))
                .andExpect(jsonPath("$.python_engine_reachable").value(true));
    }

    @Test
    void pythonBridgeEndpointReturnsUpstreamHealthAndReady() throws Exception {
        when(healthService.verifyPythonEngineHealth()).thenReturn(new PythonBridgeHealthResponse(
                "moodsync-spring-backend",
                "http://127.0.0.1:8089",
                new PythonHealthResponse("ok", "moodsync-ai", "1.0.0"),
                new PythonReadyResponse(true, Map.of("database", true, "storage", true)),
                Instant.parse("2026-12-25T11:40:00Z")
        ));

        mockMvc.perform(get("/api/v1/health/python"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.python_health.status").value("ok"))
                .andExpect(jsonPath("$.python_health.service").value("moodsync-ai"))
                .andExpect(jsonPath("$.python_ready.ready").value(true));
    }

    @Test
    void pythonBridgeEndpointReturns503WhenPythonEngineOffline() throws Exception {
        when(healthService.verifyPythonEngineHealth())
                .thenThrow(new PythonEngineUnavailableException("Unable to reach Python audio engine"));

        mockMvc.perform(get("/api/v1/health/python"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.error.code").value("PYTHON_ENGINE_UNAVAILABLE"))
                .andExpect(jsonPath("$.error.retryable").value(true));
    }

    @Test
    void readyEndpointReturns200WhenReadyAnd503WhenPythonDown() throws Exception {
        when(healthService.getReadiness()).thenReturn(new PythonReadyResponse(
                true,
                Map.of(
                        "spring_backend", true,
                        "python_engine_reachable", true,
                        "python_database", true,
                        "python_storage", true
                )
        ));

        mockMvc.perform(get("/ready"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ready").value(true))
                .andExpect(jsonPath("$.checks.spring_backend").value(true))
                .andExpect(jsonPath("$.checks.python_engine_reachable").value(true));

        when(healthService.getReadiness()).thenReturn(new PythonReadyResponse(
                false,
                Map.of(
                        "spring_backend", true,
                        "python_engine_reachable", false,
                        "python_database", false,
                        "python_storage", false
                )
        ));

        mockMvc.perform(get("/ready"))
                .andExpect(status().isServiceUnavailable())
                .andExpect(jsonPath("$.ready").value(false))
                .andExpect(jsonPath("$.checks.spring_backend").value(true))
                .andExpect(jsonPath("$.checks.python_engine_reachable").value(false));
    }
}
