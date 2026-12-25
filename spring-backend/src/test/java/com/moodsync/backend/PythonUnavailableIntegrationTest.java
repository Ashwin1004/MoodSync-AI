package com.moodsync.backend;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import java.io.IOException;
import java.net.ServerSocket;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class PythonUnavailableIntegrationTest {

    private static int closedPort;

    @LocalServerPort
    private int springPort;

    @Autowired
    private TestRestTemplate restTemplate;

    @BeforeAll
    static void findClosedPort() throws IOException {
        try (ServerSocket socket = new ServerSocket(0)) {
            closedPort = socket.getLocalPort();
        }
    }

    @DynamicPropertySource
    static void configureUnreachablePython(DynamicPropertyRegistry registry) {
        registry.add("python.engine.base-url", () -> "http://127.0.0.1:" + closedPort);
        registry.add("python.engine.timeout-ms", () -> "1500");
    }

    @Test
    void livenessStays200WhileReadinessAndJobEndpointsReport503WhenPythonDown() {
        ResponseEntity<JsonNode> liveness = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/health",
                JsonNode.class
        );
        assertThat(liveness.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(liveness.getBody().get("status").asText()).isEqualTo("ok");
        assertThat(liveness.getBody().get("python_engine_reachable").asBoolean()).isFalse();

        ResponseEntity<JsonNode> readiness = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/ready",
                JsonNode.class
        );
        assertThat(readiness.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(readiness.getBody().get("ready").asBoolean()).isFalse();
        assertThat(readiness.getBody().get("checks").get("spring_backend").asBoolean()).isTrue();
        assertThat(readiness.getBody().get("checks").get("python_engine_reachable").asBoolean()).isFalse();

        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        ResponseEntity<JsonNode> submitRes = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/music/jobs",
                HttpMethod.POST,
                new HttpEntity<>("{\"prompt\":\"Calm ambient piano\",\"duration_seconds\":30}", headers),
                JsonNode.class
        );
        assertThat(submitRes.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(submitRes.getBody().get("error").get("code").asText()).isEqualTo("PYTHON_ENGINE_UNAVAILABLE");
        assertThat(submitRes.getBody().get("error").get("retryable").asBoolean()).isTrue();
    }
}
