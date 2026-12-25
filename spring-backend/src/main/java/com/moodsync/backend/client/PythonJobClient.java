package com.moodsync.backend.client;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.moodsync.backend.config.PythonEngineProperties;
import com.moodsync.backend.dto.ApiErrorResponse;
import com.moodsync.backend.dto.CreateMusicJobRequest;
import com.moodsync.backend.dto.CreateMusicJobResponse;
import com.moodsync.backend.dto.JobStatusResponse;
import com.moodsync.backend.exception.PythonEngineTimeoutException;
import com.moodsync.backend.exception.PythonEngineUnavailableException;
import com.moodsync.backend.exception.UpstreamApiException;
import java.io.Closeable;
import java.io.IOException;
import java.io.PipedInputStream;
import java.io.PipedOutputStream;
import java.time.Duration;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicReference;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.core.io.buffer.DataBufferUtils;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;
import org.springframework.web.reactive.function.client.ClientResponse;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import reactor.core.Disposable;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;

@Component
public class PythonJobClient {

    private static final int STREAM_PIPE_BUFFER_BYTES = 64 * 1024;
    private static final int STREAM_COPY_CHUNK_BYTES = 16 * 1024;

    private final WebClient webClient;
    private final PythonEngineProperties properties;
    private final ObjectMapper objectMapper;

    public record JobClientResponse<T>(HttpStatusCode statusCode, HttpHeaders headers, T body) {
    }

    public record StreamedArtifact(HttpStatusCode statusCode, HttpHeaders headers, StreamingResponseBody body) {
    }

    private record UpstreamStreamMetadata(HttpStatusCode statusCode, HttpHeaders headers) {
    }

    public PythonJobClient(
            WebClient pythonEngineWebClient,
            PythonEngineProperties properties,
            ObjectMapper objectMapper) {
        this.webClient = pythonEngineWebClient;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    public JobClientResponse<CreateMusicJobResponse> submitJob(
            CreateMusicJobRequest request,
            String correlationId,
            String idempotencyKey,
            String authorization,
            String apiKey) {
        try {
            return webClient.post()
                    .uri("/api/v1/music/jobs")
                    .contentType(MediaType.APPLICATION_JSON)
                    .headers(h -> applyCommonHeaders(h, correlationId, idempotencyKey, authorization, apiKey))
                    .bodyValue(request)
                    .exchangeToMono(res -> readJsonOrThrow(res, CreateMusicJobResponse.class))
                    .timeout(Duration.ofMillis(properties.getTimeoutMs()))
                    .block();
        } catch (RuntimeException ex) {
            throw mapClientException("submitting music job", ex);
        }
    }

    public JobClientResponse<JobStatusResponse> getJobStatus(
            String jobId,
            String correlationId,
            String authorization,
            String apiKey) {
        try {
            return webClient.get()
                    .uri("/api/v1/jobs/{jobId}", jobId)
                    .headers(h -> applyCommonHeaders(h, correlationId, null, authorization, apiKey))
                    .exchangeToMono(res -> readJsonOrThrow(res, JobStatusResponse.class))
                    .timeout(Duration.ofMillis(properties.getTimeoutMs()))
                    .block();
        } catch (RuntimeException ex) {
            throw mapClientException("fetching job status", ex);
        }
    }

    public JobClientResponse<CreateMusicJobResponse> retryJob(
            String jobId,
            String correlationId,
            String authorization,
            String apiKey) {
        try {
            return webClient.post()
                    .uri("/api/v1/jobs/{jobId}/retry", jobId)
                    .headers(h -> applyCommonHeaders(h, correlationId, null, authorization, apiKey))
                    .exchangeToMono(res -> readJsonOrThrow(res, CreateMusicJobResponse.class))
                    .timeout(Duration.ofMillis(properties.getTimeoutMs()))
                    .block();
        } catch (RuntimeException ex) {
            throw mapClientException("retrying music job", ex);
        }
    }

    public StreamedArtifact streamArtifact(
            String jobId,
            String artifactName,
            String correlationId,
            String authorization,
            String apiKey,
            String rangeHeader,
            String ifRangeHeader) {
        PipedInputStream pipedIn;
        PipedOutputStream pipedOut;
        try {
            pipedIn = new PipedInputStream(STREAM_PIPE_BUFFER_BYTES);
            pipedOut = new PipedOutputStream(pipedIn);
        } catch (IOException ex) {
            throw new IllegalStateException("Failed to initialize artifact stream pipe", ex);
        }

        CompletableFuture<UpstreamStreamMetadata> metadataFuture = new CompletableFuture<>();
        AtomicReference<Throwable> streamErrorRef = new AtomicReference<>();
        AtomicReference<Disposable> subscriptionRef = new AtomicReference<>();

        Disposable subscription = webClient.get()
                .uri("/api/v1/jobs/{jobId}/files/{artifactName}", jobId, artifactName)
                .headers(h -> {
                    applyCommonHeaders(h, correlationId, null, authorization, apiKey);
                    if (StringUtils.hasText(rangeHeader)) {
                        h.set(HttpHeaders.RANGE, rangeHeader);
                    }
                    if (StringUtils.hasText(ifRangeHeader)) {
                        h.set(HttpHeaders.IF_RANGE, ifRangeHeader);
                    }
                })
                .exchangeToMono(res -> handleArtifactExchange(res, metadataFuture, pipedOut, streamErrorRef))
                .timeout(Duration.ofMillis(properties.getStreamTimeoutMs()))
                .doOnError(err -> {
                    closeQuietly(pipedOut);
                    if (!metadataFuture.isDone()) {
                        metadataFuture.completeExceptionally(mapClientException("streaming artifact", err));
                    }
                })
                .subscribe(
                        unused -> {},
                        err -> {}
                );
        subscriptionRef.set(subscription);

        UpstreamStreamMetadata meta;
        try {
            meta = metadataFuture.get(properties.getTimeoutMs(), TimeUnit.MILLISECONDS);
        } catch (TimeoutException ex) {
            subscription.dispose();
            closeQuietly(pipedOut);
            closeQuietly(pipedIn);
            throw new PythonEngineTimeoutException(
                    "Timed out waiting for Python engine artifact headers for " + artifactName, ex);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            subscription.dispose();
            closeQuietly(pipedOut);
            closeQuietly(pipedIn);
            throw new PythonEngineUnavailableException("Interrupted while streaming artifact", ex);
        } catch (ExecutionException ex) {
            subscription.dispose();
            closeQuietly(pipedOut);
            closeQuietly(pipedIn);
            Throwable cause = ex.getCause();
            if (cause instanceof RuntimeException runtimeEx) {
                throw runtimeEx;
            }
            throw mapClientException("streaming artifact", cause);
        }

        StreamingResponseBody body = outputStream -> {
            byte[] chunk = new byte[STREAM_COPY_CHUNK_BYTES];
            try (pipedIn) {
                int read;
                while ((read = pipedIn.read(chunk)) != -1) {
                    outputStream.write(chunk, 0, read);
                }
                outputStream.flush();
                Throwable streamErr = streamErrorRef.get();
                if (streamErr != null) {
                    throw new IOException("Python engine artifact stream interrupted", streamErr);
                }
            } finally {
                Disposable active = subscriptionRef.get();
                if (active != null && !active.isDisposed()) {
                    active.dispose();
                }
            }
        };

        return new StreamedArtifact(meta.statusCode(), meta.headers(), body);
    }

    private Mono<Void> handleArtifactExchange(
            ClientResponse res,
            CompletableFuture<UpstreamStreamMetadata> metadataFuture,
            PipedOutputStream pipedOut,
            AtomicReference<Throwable> streamErrorRef) {
        HttpStatusCode statusCode = res.statusCode();
        HttpHeaders headers = HttpHeaders.readOnlyHttpHeaders(res.headers().asHttpHeaders());

        if (statusCode.isError()) {
            closeQuietly(pipedOut);
            return res.bodyToMono(byte[].class)
                    .defaultIfEmpty(new byte[0])
                    .doOnNext(bytes -> metadataFuture.completeExceptionally(buildUpstreamException(statusCode, bytes)))
                    .then();
        }

        metadataFuture.complete(new UpstreamStreamMetadata(statusCode, headers));
        return DataBufferUtils.write(
                        res.bodyToFlux(DataBuffer.class).publishOn(Schedulers.boundedElastic()),
                        pipedOut
                )
                .doOnNext(DataBufferUtils::release)
                .doOnError(err -> {
                    streamErrorRef.set(err);
                    closeQuietly(pipedOut);
                })
                .doOnComplete(() -> closeQuietly(pipedOut))
                .doOnCancel(() -> closeQuietly(pipedOut))
                .then();
    }

    private <T> Mono<JobClientResponse<T>> readJsonOrThrow(ClientResponse res, Class<T> targetClass) {
        HttpStatusCode statusCode = res.statusCode();
        HttpHeaders headers = HttpHeaders.readOnlyHttpHeaders(res.headers().asHttpHeaders());
        return res.bodyToMono(byte[].class)
                .defaultIfEmpty(new byte[0])
                .map(bytes -> {
                    if (statusCode.isError()) {
                        throw buildUpstreamException(statusCode, bytes);
                    }
                    try {
                        T decoded = objectMapper.readValue(bytes, targetClass);
                        return new JobClientResponse<>(statusCode, headers, decoded);
                    } catch (IOException ex) {
                        throw new UpstreamApiException(
                                HttpStatus.BAD_GATEWAY,
                                new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                                        "UPSTREAM_BAD_RESPONSE",
                                        "Python engine returned an unreadable JSON payload.",
                                        true,
                                        null
                                ))
                        );
                    }
                });
    }

    private UpstreamApiException buildUpstreamException(HttpStatusCode statusCode, byte[] bytes) {
        if (bytes != null && bytes.length > 0) {
            try {
                ApiErrorResponse parsed = objectMapper.readValue(bytes, ApiErrorResponse.class);
                if (parsed != null && parsed.error() != null && StringUtils.hasText(parsed.error().code())) {
                    return new UpstreamApiException(statusCode, parsed);
                }
            } catch (IOException ignored) {
                // Fallback below when upstream body is non-JSON or unexpected
            }
        }
        return new UpstreamApiException(
                statusCode.is5xxServerError() ? HttpStatus.BAD_GATEWAY : statusCode,
                new ApiErrorResponse(new ApiErrorResponse.ErrorDetail(
                        "UPSTREAM_BAD_RESPONSE",
                        "Unexpected response from Python engine (HTTP " + statusCode.value() + ").",
                        statusCode.is5xxServerError(),
                        null
                ))
        );
    }

    private RuntimeException mapClientException(String action, Throwable ex) {
        if (ex instanceof UpstreamApiException upstream) {
            return upstream;
        }
        if (ex instanceof PythonEngineTimeoutException timeout) {
            return timeout;
        }
        if (ex instanceof PythonEngineUnavailableException unavailable) {
            return unavailable;
        }
        Throwable cursor = ex;
        while (cursor != null) {
            if (cursor instanceof TimeoutException
                    || cursor instanceof io.netty.handler.timeout.TimeoutException
                    || cursor instanceof java.net.SocketTimeoutException) {
                return new PythonEngineTimeoutException(
                        "Timed out while " + action + " against Python engine at " + properties.getBaseUrl(),
                        ex
                );
            }
            cursor = cursor.getCause();
        }
        return new PythonEngineUnavailableException(
                "Unable to communicate with Python engine while " + action + " at " + properties.getBaseUrl(),
                ex
        );
    }

    private static void applyCommonHeaders(
            HttpHeaders headers,
            String correlationId,
            String idempotencyKey,
            String authorization,
            String apiKey) {
        if (StringUtils.hasText(correlationId)) {
            headers.set("X-Correlation-Id", correlationId);
        }
        if (StringUtils.hasText(idempotencyKey)) {
            headers.set("Idempotency-Key", idempotencyKey);
        }
        if (StringUtils.hasText(authorization)) {
            headers.set(HttpHeaders.AUTHORIZATION, authorization);
        }
        if (StringUtils.hasText(apiKey)) {
            headers.set("X-API-Key", apiKey);
        }
    }

    private static void closeQuietly(Closeable closeable) {
        if (closeable != null) {
            try {
                closeable.close();
            } catch (IOException ignored) {
                // Ignore close failures on stream teardown
            }
        }
    }
}
