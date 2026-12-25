package com.moodsync.backend;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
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
class JobOrchestrationIntegrationTest {

    private static HttpServer mockPythonServer;
    private static int mockPythonPort;

    private static final AtomicReference<HandlerMode> HANDLER_MODE = new AtomicReference<>(HandlerMode.NORMAL);
    private static final Map<String, String> LAST_CAPTURED_HEADERS = new ConcurrentHashMap<>();
    private static final AtomicReference<String> LAST_CAPTURED_BODY = new AtomicReference<>("");
    private static final byte[] MOCK_WAV_BYTES = "RIFF____WAVEfmt MOCKAUDIOBYTES0123456789".getBytes(StandardCharsets.US_ASCII);

    enum HandlerMode {
        NORMAL,
        IDEMPOTENCY_CONFLICT,
        SLOW_TIMEOUT,
        PYTHON_READY_FALSE,
        PYTHON_UNEXPECTED_HTML,
        TRUNCATED_STREAM
    }

    @LocalServerPort
    private int springPort;

    @Autowired
    private TestRestTemplate restTemplate;

    @Autowired
    private ObjectMapper objectMapper;

    @BeforeAll
    static void startMockPythonServer() throws IOException {
        mockPythonServer = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        mockPythonPort = mockPythonServer.getAddress().getPort();
        mockPythonServer.setExecutor(Executors.newCachedThreadPool());
        mockPythonServer.createContext("/", JobOrchestrationIntegrationTest::dispatchMockPython);
        mockPythonServer.start();
    }

    @AfterAll
    static void stopMockPythonServer() {
        if (mockPythonServer != null) {
            mockPythonServer.stop(0);
        }
    }

    @DynamicPropertySource
    static void registerDynamicProperties(DynamicPropertyRegistry registry) {
        registry.add("python.engine.base-url", () -> "http://127.0.0.1:" + mockPythonPort);
        registry.add("python.engine.timeout-ms", () -> "800");
        registry.add("python.engine.stream-timeout-ms", () -> "3000");
    }

    @BeforeEach
    void resetMockState() {
        HANDLER_MODE.set(HandlerMode.NORMAL);
        LAST_CAPTURED_HEADERS.clear();
        LAST_CAPTURED_BODY.set("");
    }

    private static void dispatchMockPython(HttpExchange exchange) throws IOException {
        String method = exchange.getRequestMethod();
        String path = exchange.getRequestURI().getPath();
        byte[] reqBytes = exchange.getRequestBody().readAllBytes();
        LAST_CAPTURED_BODY.set(new String(reqBytes, StandardCharsets.UTF_8));
        LAST_CAPTURED_HEADERS.clear();
        exchange.getRequestHeaders().forEach((k, v) -> {
            if (!v.isEmpty()) {
                LAST_CAPTURED_HEADERS.put(k.toLowerCase(), v.get(0));
            }
        });

        HandlerMode mode = HANDLER_MODE.get();
        if (mode == HandlerMode.SLOW_TIMEOUT) {
            try {
                Thread.sleep(1500);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
        if (mode == HandlerMode.PYTHON_UNEXPECTED_HTML) {
            sendResponse(exchange, 502, "text/html", "<html><body>Bad Gateway</body></html>".getBytes(StandardCharsets.UTF_8));
            return;
        }

        if ("GET".equals(method) && "/health".equals(path)) {
            sendJson(exchange, 200, "{\"status\":\"ok\",\"service\":\"moodsync-ai\",\"version\":\"1.0.0\"}");
            return;
        }

        if ("GET".equals(method) && "/ready".equals(path)) {
            if (mode == HandlerMode.PYTHON_READY_FALSE) {
                sendJson(exchange, 503, "{\"ready\":false,\"checks\":{\"database\":true,\"storage\":false}}");
            } else {
                sendJson(exchange, 200, "{\"ready\":true,\"checks\":{\"database\":true,\"storage\":true}}");
            }
            return;
        }

        if ("POST".equals(method) && "/api/v1/music/jobs".equals(path)) {
            if (mode == HandlerMode.IDEMPOTENCY_CONFLICT) {
                sendJson(exchange, 409,
                        "{\"error\":{\"code\":\"IDEMPOTENCY_CONFLICT\",\"message\":\"Idempotency-Key reused with a different request payload.\",\"retryable\":false,\"details\":null}}");
                return;
            }
            String corr = LAST_CAPTURED_HEADERS.getOrDefault("x-correlation-id", "corr-fallback");
            exchange.getResponseHeaders().set("X-Correlation-Id", corr);
            sendJson(exchange, 202,
                    "{\"job_id\":\"job-123\",\"status\":\"queued\",\"created_at\":\"2026-12-25T11:45:00Z\",\"status_url\":\"/api/v1/jobs/job-123\"}");
            return;
        }

        if ("GET".equals(method) && "/api/v1/jobs/job-123".equals(path)) {
            String base = "http://127.0.0.1:" + mockPythonPort;
            String corr = LAST_CAPTURED_HEADERS.getOrDefault("x-correlation-id", "corr-fallback");
            exchange.getResponseHeaders().set("X-Correlation-Id", corr);
            String json = """
                    {
                      "job_id": "job-123",
                      "status": "validation_failed",
                      "processing_status": "completed",
                      "validation_status": "failed",
                      "validation_passed": false,
                      "technical_validation_passed": true,
                      "stem_separation_passed": false,
                      "source_presence_passed": true,
                      "prompt_fidelity_passed": false,
                      "vocal_compliance_passed": true,
                      "requested_instruments": ["upright bass", "piano"],
                      "detected_instruments": ["harmonic_group"],
                      "missing_required_instruments": ["upright bass"],
                      "instrument_presence_checks": [{"instrument": "upright bass", "status": "separation_failure_misassigned"}],
                      "validation_errors": ["Bass misassigned to harmony stem"],
                      "validation_checks": {"loudness_in_range": true, "no_stem_separation_failure": false},
                      "warnings": ["Acoustic verification only"],
                      "progress": 100,
                      "created_at": "2026-12-25T11:45:00.123456",
                      "updated_at": "2026-12-25T11:45:45.654321",
                      "error": null,
                      "result_urls": {
                        "mix_wav": "%s/api/v1/jobs/job-123/files/mix_wav",
                        "mix_mp3": "%s/api/v1/jobs/job-123/files/mix_mp3",
                        "drums": "%s/api/v1/jobs/job-123/files/drums",
                        "bass": "%s/api/v1/jobs/job-123/files/bass",
                        "harmony": "%s/api/v1/jobs/job-123/files/harmony",
                        "manifest": "%s/api/v1/jobs/job-123/files/manifest"
                      },
                      "retry_url": "/api/v1/jobs/job-123/retry"
                    }
                    """.formatted(base, base, base, base, base, base);
            sendJson(exchange, 200, json);
            return;
        }

        if ("GET".equals(method) && "/api/v1/jobs/unknown-id".equals(path)) {
            sendJson(exchange, 404,
                    "{\"error\":{\"code\":\"JOB_NOT_FOUND\",\"message\":\"Job unknown-id not found.\",\"retryable\":false,\"details\":null}}");
            return;
        }

        if ("POST".equals(method) && "/api/v1/jobs/job-123/retry".equals(path)) {
            String corr = LAST_CAPTURED_HEADERS.getOrDefault("x-correlation-id", "corr-fallback");
            exchange.getResponseHeaders().set("X-Correlation-Id", corr);
            sendJson(exchange, 202,
                    "{\"job_id\":\"job-123\",\"status\":\"queued\",\"created_at\":\"2026-12-25T11:46:00Z\",\"status_url\":\"/api/v1/jobs/job-123\"}");
            return;
        }

        if ("GET".equals(method) && "/api/v1/jobs/job-123/files/mix_wav".equals(path)) {
            if (mode == HandlerMode.TRUNCATED_STREAM) {
                exchange.getResponseHeaders().set("Content-Type", "audio/wav");
                exchange.sendResponseHeaders(200, 5000);
                try (OutputStream os = exchange.getResponseBody()) {
                    os.write("RIFF_TRUNC".getBytes(StandardCharsets.US_ASCII));
                    os.flush();
                }
                return;
            }
            String range = LAST_CAPTURED_HEADERS.get("range");
            exchange.getResponseHeaders().set("Accept-Ranges", "bytes");
            exchange.getResponseHeaders().set("Content-Disposition", "attachment; filename=\"mix.wav\"");
            if (range != null && range.startsWith("bytes=0-9")) {
                byte[] slice = Arrays.copyOfRange(MOCK_WAV_BYTES, 0, 10);
                exchange.getResponseHeaders().set("Content-Range", "bytes 0-9/" + MOCK_WAV_BYTES.length);
                sendResponse(exchange, 206, "audio/wav", slice);
            } else {
                sendResponse(exchange, 200, "audio/wav", MOCK_WAV_BYTES);
            }
            return;
        }

        sendJson(exchange, 404, "{\"error\":{\"code\":\"NOT_FOUND\",\"message\":\"Route not found\",\"retryable\":false,\"details\":null}}");
    }

    private static void sendJson(HttpExchange exchange, int status, String json) throws IOException {
        sendResponse(exchange, status, "application/json", json.getBytes(StandardCharsets.UTF_8));
    }

    private static void sendResponse(HttpExchange exchange, int status, String contentType, byte[] body) throws IOException {
        exchange.getResponseHeaders().set("Content-Type", contentType);
        exchange.sendResponseHeaders(status, body.length);
        try (OutputStream os = exchange.getResponseBody()) {
            os.write(body);
        }
    }

    @Test
    void submitJobValidatesForwardsHeadersAndPreserves202Contract() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.set("Idempotency-Key", "idem-abc-123");
        headers.set("X-Correlation-Id", "corr-xyz-999");

        String body = """
                {
                  "prompt": "Warm cinematic upright bass and brushed drums",
                  "duration_seconds": 30.0,
                  "instrumental": true,
                  "requested_bpm": 88.0,
                  "requested_key": "D minor"
                }
                """;

        ResponseEntity<JsonNode> res = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/music/jobs",
                HttpMethod.POST,
                new HttpEntity<>(body, headers),
                JsonNode.class
        );

        assertThat(res.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        assertThat(res.getHeaders().getFirst("X-Correlation-Id")).isEqualTo("corr-xyz-999");
        assertThat(res.getBody().get("job_id").asText()).isEqualTo("job-123");
        assertThat(res.getBody().get("status").asText()).isEqualTo("queued");
        assertThat(res.getBody().get("status_url").asText()).isEqualTo("/api/v1/jobs/job-123");

        assertThat(LAST_CAPTURED_HEADERS).containsEntry("idempotency-key", "idem-abc-123");
        assertThat(LAST_CAPTURED_HEADERS).containsEntry("x-correlation-id", "corr-xyz-999");
        JsonNode sent = objectMapper.readTree(LAST_CAPTURED_BODY.get());
        assertThat(sent.get("duration_seconds").asDouble()).isEqualTo(30.0);
        assertThat(sent.get("requested_bpm").asDouble()).isEqualTo(88.0);
    }

    @Test
    void submitJobRejectsInvalidRequestWith422WithoutCallingPython() {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        String invalidBody = """
                {
                  "prompt": "a",
                  "duration_seconds": 1.0,
                  "requested_bpm": 999
                }
                """;

        ResponseEntity<JsonNode> res = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/music/jobs",
                HttpMethod.POST,
                new HttpEntity<>(invalidBody, headers),
                JsonNode.class
        );

        assertThat(res.getStatusCode()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY);
        assertThat(res.getBody().get("error").get("code").asText()).isEqualTo("REQUEST_VALIDATION_ERROR");
        assertThat(LAST_CAPTURED_BODY.get()).isEmpty();
    }

    @Test
    void submitJobPropagates409IdempotencyConflictFromPython() {
        HANDLER_MODE.set(HandlerMode.IDEMPOTENCY_CONFLICT);
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.set("Idempotency-Key", "idem-dup");

        String body = "{\"prompt\":\"Lo-fi piano beat\",\"duration_seconds\":30}";
        ResponseEntity<JsonNode> res = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/music/jobs",
                HttpMethod.POST,
                new HttpEntity<>(body, headers),
                JsonNode.class
        );

        assertThat(res.getStatusCode()).isEqualTo(HttpStatus.CONFLICT);
        assertThat(res.getBody().get("error").get("code").asText()).isEqualTo("IDEMPOTENCY_CONFLICT");
    }

    @Test
    void getJobStatusPreservesAllValidationFieldsAndRewritesResultUrls() {
        ResponseEntity<JsonNode> res = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123",
                JsonNode.class
        );

        assertThat(res.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode json = res.getBody();
        assertThat(json.get("status").asText()).isEqualTo("validation_failed");
        assertThat(json.get("processing_status").asText()).isEqualTo("completed");
        assertThat(json.get("validation_status").asText()).isEqualTo("failed");
        assertThat(json.get("validation_passed").asBoolean()).isFalse();
        assertThat(json.get("technical_validation_passed").asBoolean()).isTrue();
        assertThat(json.get("stem_separation_passed").asBoolean()).isFalse();
        assertThat(json.get("source_presence_passed").asBoolean()).isTrue();
        assertThat(json.get("prompt_fidelity_passed").asBoolean()).isFalse();
        assertThat(json.get("vocal_compliance_passed").asBoolean()).isTrue();
        assertThat(json.get("missing_required_instruments").get(0).asText()).isEqualTo("upright bass");
        assertThat(json.get("retry_url").asText()).isEqualTo("/api/v1/jobs/job-123/retry");
        assertThat(json.get("result_urls").get("mix_wav").asText())
                .isEqualTo("http://localhost:" + springPort + "/api/v1/jobs/job-123/files/mix_wav");
    }

    @Test
    void unknownJobReturns404WithStructuredError() {
        ResponseEntity<JsonNode> res = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/unknown-id",
                JsonNode.class
        );

        assertThat(res.getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND);
        assertThat(res.getBody().get("error").get("code").asText()).isEqualTo("JOB_NOT_FOUND");
    }

    @Test
    void retryJobForwardsToPythonAndPreserves202Contract() {
        ResponseEntity<JsonNode> res = restTemplate.postForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123/retry",
                null,
                JsonNode.class
        );

        assertThat(res.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        assertThat(res.getBody().get("job_id").asText()).isEqualTo("job-123");
        assertThat(res.getBody().get("status").asText()).isEqualTo("queued");
    }

    @Test
    void artifactProxyStreamsFullWavAndSupports206RangeAndRejectsInvalidArtifact() {
        ResponseEntity<byte[]> fullRes = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123/files/mix_wav",
                byte[].class
        );
        assertThat(fullRes.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(fullRes.getHeaders().getContentType()).hasToString("audio/wav");
        assertThat(fullRes.getHeaders().getFirst(HttpHeaders.CONTENT_DISPOSITION)).contains("mix.wav");
        assertThat(fullRes.getHeaders().getContentLength()).isEqualTo(MOCK_WAV_BYTES.length);
        assertThat(fullRes.getBody()).isEqualTo(MOCK_WAV_BYTES);

        HttpHeaders rangeHeaders = new HttpHeaders();
        rangeHeaders.set(HttpHeaders.RANGE, "bytes=0-9");
        ResponseEntity<byte[]> rangeRes = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123/files/mix_wav",
                HttpMethod.GET,
                new HttpEntity<>(rangeHeaders),
                byte[].class
        );
        assertThat(rangeRes.getStatusCode()).isEqualTo(HttpStatus.PARTIAL_CONTENT);
        assertThat(rangeRes.getHeaders().getFirst(HttpHeaders.CONTENT_RANGE))
                .isEqualTo("bytes 0-9/" + MOCK_WAV_BYTES.length);
        assertThat(rangeRes.getBody()).isEqualTo(Arrays.copyOfRange(MOCK_WAV_BYTES, 0, 10));

        ResponseEntity<JsonNode> badArtifactRes = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123/files/invalid_stem",
                JsonNode.class
        );
        assertThat(badArtifactRes.getStatusCode()).isEqualTo(HttpStatus.BAD_REQUEST);
        assertThat(badArtifactRes.getBody().get("error").get("code").asText()).isEqualTo("INVALID_ARTIFACT_NAME");
    }

    @Test
    void readinessAndTimeoutAndUnexpectedUpstreamHandledCleanly() {
        ResponseEntity<JsonNode> readyOk = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/ready",
                JsonNode.class
        );
        assertThat(readyOk.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(readyOk.getBody().get("ready").asBoolean()).isTrue();
        assertThat(readyOk.getBody().get("checks").get("spring_backend").asBoolean()).isTrue();
        assertThat(readyOk.getBody().get("checks").get("python_engine_reachable").asBoolean()).isTrue();

        HANDLER_MODE.set(HandlerMode.PYTHON_READY_FALSE);
        ResponseEntity<JsonNode> readyFail = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/ready",
                JsonNode.class
        );
        assertThat(readyFail.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(readyFail.getBody().get("ready").asBoolean()).isFalse();

        HANDLER_MODE.set(HandlerMode.PYTHON_UNEXPECTED_HTML);
        ResponseEntity<JsonNode> badGateway = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123",
                JsonNode.class
        );
        assertThat(badGateway.getStatusCode()).isEqualTo(HttpStatus.BAD_GATEWAY);
        assertThat(badGateway.getBody().get("error").get("code").asText()).isEqualTo("UPSTREAM_BAD_RESPONSE");

        HANDLER_MODE.set(HandlerMode.SLOW_TIMEOUT);
        ResponseEntity<JsonNode> timeoutRes = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123",
                JsonNode.class
        );
        assertThat(timeoutRes.getStatusCode()).isEqualTo(HttpStatus.GATEWAY_TIMEOUT);
        assertThat(timeoutRes.getBody().get("error").get("code").asText()).isEqualTo("PYTHON_ENGINE_TIMEOUT");
        assertThat(timeoutRes.getBody().get("error").get("retryable").asBoolean()).isTrue();
    }

    @Test
    void securityAndReliabilityGuardsProtectActuatorCallbacksHeadersAndStreams() throws Exception {
        // 1. Actuator health must stay minimal without leaking disk paths
        ResponseEntity<JsonNode> actuator = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/actuator/health",
                JsonNode.class
        );
        assertThat(actuator.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(actuator.getBody().get("status").asText()).isEqualTo("UP");
        assertThat(actuator.getBody().has("components")).isFalse();

        // 2. Actuator /info must not be exposed publicly
        ResponseEntity<String> infoRes = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/actuator/info",
                String.class
        );
        assertThat(infoRes.getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND);

        // 3. SSRF callback URLs (loopback and cloud metadata) blocked locally with 422
        HttpHeaders jsonHeaders = new HttpHeaders();
        jsonHeaders.setContentType(MediaType.APPLICATION_JSON);
        for (String unsafeUrl : List.of(
                "http://169.254.169.254/latest/meta-data/",
                "http://127.0.0.1:8089/health",
                "http://localhost:8090/health"
        )) {
            String ssrfBody = """
                    {"prompt":"Warm piano ambient","duration_seconds":30,"callback_url":"%s"}
                    """.formatted(unsafeUrl);
            ResponseEntity<JsonNode> ssrfRes = restTemplate.exchange(
                    "http://localhost:" + springPort + "/api/v1/music/jobs",
                    HttpMethod.POST,
                    new HttpEntity<>(ssrfBody, jsonHeaders),
                    JsonNode.class
            );
            assertThat(ssrfRes.getStatusCode()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY);
            assertThat(ssrfRes.getBody().get("error").get("code").asText()).isEqualTo("REQUEST_VALIDATION_ERROR");
        }

        // 4. Malformed JSON -> 422 without stack trace
        ResponseEntity<JsonNode> malformedRes = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/music/jobs",
                HttpMethod.POST,
                new HttpEntity<>("{\"prompt\":", jsonHeaders),
                JsonNode.class
        );
        assertThat(malformedRes.getStatusCode()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY);
        assertThat(malformedRes.getBody().get("error").get("code").asText()).isEqualTo("REQUEST_VALIDATION_ERROR");

        // 5. Oversized Idempotency-Key and unsafe job_id rejected with 400
        HttpHeaders badHeaders = new HttpHeaders();
        badHeaders.setContentType(MediaType.APPLICATION_JSON);
        badHeaders.set("Idempotency-Key", "k".repeat(129));
        ResponseEntity<JsonNode> keyTooLong = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/music/jobs",
                HttpMethod.POST,
                new HttpEntity<>("{\"prompt\":\"Warm acoustic piano\",\"duration_seconds\":30}", badHeaders),
                JsonNode.class
        );
        assertThat(keyTooLong.getStatusCode()).isEqualTo(HttpStatus.BAD_REQUEST);
        assertThat(keyTooLong.getBody().get("error").get("code").asText()).isEqualTo("INVALID_HEADER");

        ResponseEntity<JsonNode> badJobId = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/api/v1/jobs/bad..id",
                JsonNode.class
        );
        assertThat(badJobId.getStatusCode()).isEqualTo(HttpStatus.BAD_REQUEST);
        assertThat(badJobId.getBody().get("error").get("code").asText()).isEqualTo("INVALID_JOB_ID");

        // 6. If-Range forwarded with Range
        HttpHeaders ifRangeHeaders = new HttpHeaders();
        ifRangeHeaders.set(HttpHeaders.RANGE, "bytes=0-9");
        ifRangeHeaders.set(HttpHeaders.IF_RANGE, "\"etag-123\"");
        ResponseEntity<byte[]> ifRangeRes = restTemplate.exchange(
                "http://localhost:" + springPort + "/api/v1/jobs/job-123/files/mix_wav",
                HttpMethod.GET,
                new HttpEntity<>(ifRangeHeaders),
                byte[].class
        );
        assertThat(ifRangeRes.getStatusCode()).isEqualTo(HttpStatus.PARTIAL_CONTENT);
        assertThat(LAST_CAPTURED_HEADERS).containsEntry("if-range", "\"etag-123\"");

        // 7. Concurrent job submissions succeed cleanly
        ExecutorService pool = Executors.newFixedThreadPool(5);
        CountDownLatch readyLatch = new CountDownLatch(5);
        List<Future<HttpStatus>> futures = new ArrayList<>();
        for (int i = 0; i < 5; i++) {
            final int idx = i;
            futures.add(pool.submit(() -> {
                readyLatch.countDown();
                readyLatch.await(3, TimeUnit.SECONDS);
                HttpHeaders h = new HttpHeaders();
                h.setContentType(MediaType.APPLICATION_JSON);
                h.set("Idempotency-Key", "concurrent-" + idx);
                h.set("X-Correlation-Id", "corr-concurrent-" + idx);
                ResponseEntity<JsonNode> r = restTemplate.exchange(
                        "http://localhost:" + springPort + "/api/v1/music/jobs",
                        HttpMethod.POST,
                        new HttpEntity<>("{\"prompt\":\"Concurrent piano check\",\"duration_seconds\":30}", h),
                        JsonNode.class
                );
                return HttpStatus.valueOf(r.getStatusCode().value());
            }));
        }
        for (Future<HttpStatus> f : futures) {
            assertThat(f.get(5, TimeUnit.SECONDS)).isEqualTo(HttpStatus.ACCEPTED);
        }
        pool.shutdownNow();

        // 8. Interrupted / truncated upstream stream fails cleanly without hanging subsequent requests
        HANDLER_MODE.set(HandlerMode.TRUNCATED_STREAM);
        try {
            restTemplate.getForEntity(
                    "http://localhost:" + springPort + "/api/v1/jobs/job-123/files/mix_wav",
                    byte[].class
            );
        } catch (Exception ignored) {
            // Expected premature EOF exception when upstream closes mid-stream
        }
        HANDLER_MODE.set(HandlerMode.NORMAL);
        ResponseEntity<JsonNode> recovered = restTemplate.getForEntity(
                "http://localhost:" + springPort + "/health",
                JsonNode.class
        );
        assertThat(recovered.getStatusCode()).isEqualTo(HttpStatus.OK);
    }
}
