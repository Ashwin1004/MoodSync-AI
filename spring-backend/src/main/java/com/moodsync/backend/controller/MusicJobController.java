package com.moodsync.backend.controller;

import com.moodsync.backend.client.PythonJobClient;
import com.moodsync.backend.dto.CreateMusicJobRequest;
import com.moodsync.backend.dto.CreateMusicJobResponse;
import com.moodsync.backend.dto.JobStatusResponse;
import com.moodsync.backend.service.JobOrchestrationService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.util.List;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.util.StringUtils;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import org.springframework.web.servlet.support.ServletUriComponentsBuilder;

@RestController
public class MusicJobController {

    private static final List<String> PROXY_DOWNLOAD_HEADERS = List.of(
            HttpHeaders.CONTENT_TYPE,
            HttpHeaders.CONTENT_LENGTH,
            HttpHeaders.CONTENT_DISPOSITION,
            HttpHeaders.ACCEPT_RANGES,
            HttpHeaders.CONTENT_RANGE,
            HttpHeaders.ETAG,
            HttpHeaders.LAST_MODIFIED,
            HttpHeaders.CACHE_CONTROL,
            "X-Correlation-Id"
    );

    private final JobOrchestrationService orchestrationService;

    public MusicJobController(JobOrchestrationService orchestrationService) {
        this.orchestrationService = orchestrationService;
    }

    @PostMapping("/api/v1/music/jobs")
    public ResponseEntity<CreateMusicJobResponse> createMusicJob(
            @Valid @RequestBody CreateMusicJobRequest request,
            @RequestHeader(value = "Idempotency-Key", required = false) String idempotencyKey,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @RequestHeader(value = HttpHeaders.AUTHORIZATION, required = false) String authorization,
            @RequestHeader(value = "X-API-Key", required = false) String apiKey) {
        String resolvedCorrelationId = orchestrationService.resolveCorrelationId(correlationId);
        PythonJobClient.JobClientResponse<CreateMusicJobResponse> response = orchestrationService.submitJob(
                request,
                resolvedCorrelationId,
                idempotencyKey,
                authorization,
                apiKey
        );
        return ResponseEntity.status(response.statusCode())
                .headers(buildCorrelationHeader(response.headers(), resolvedCorrelationId))
                .body(response.body());
    }

    @GetMapping("/api/v1/jobs/{jobId}")
    public ResponseEntity<JobStatusResponse> getJobStatus(
            @PathVariable("jobId") String jobId,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @RequestHeader(value = HttpHeaders.AUTHORIZATION, required = false) String authorization,
            @RequestHeader(value = "X-API-Key", required = false) String apiKey,
            HttpServletRequest servletRequest) {
        String resolvedCorrelationId = orchestrationService.resolveCorrelationId(correlationId);
        String publicBaseUrl = ServletUriComponentsBuilder.fromContextPath(servletRequest).build().toUriString();
        PythonJobClient.JobClientResponse<JobStatusResponse> response = orchestrationService.getJobStatus(
                jobId,
                resolvedCorrelationId,
                authorization,
                apiKey,
                publicBaseUrl
        );
        return ResponseEntity.status(response.statusCode())
                .headers(buildCorrelationHeader(response.headers(), resolvedCorrelationId))
                .body(response.body());
    }

    @PostMapping("/api/v1/jobs/{jobId}/retry")
    public ResponseEntity<CreateMusicJobResponse> retryJob(
            @PathVariable("jobId") String jobId,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @RequestHeader(value = HttpHeaders.AUTHORIZATION, required = false) String authorization,
            @RequestHeader(value = "X-API-Key", required = false) String apiKey) {
        String resolvedCorrelationId = orchestrationService.resolveCorrelationId(correlationId);
        PythonJobClient.JobClientResponse<CreateMusicJobResponse> response = orchestrationService.retryJob(
                jobId,
                resolvedCorrelationId,
                authorization,
                apiKey
        );
        return ResponseEntity.status(response.statusCode())
                .headers(buildCorrelationHeader(response.headers(), resolvedCorrelationId))
                .body(response.body());
    }

    @GetMapping("/api/v1/jobs/{jobId}/files/{artifactName}")
    public ResponseEntity<StreamingResponseBody> downloadArtifact(
            @PathVariable("jobId") String jobId,
            @PathVariable("artifactName") String artifactName,
            @RequestHeader(value = "X-Correlation-Id", required = false) String correlationId,
            @RequestHeader(value = HttpHeaders.AUTHORIZATION, required = false) String authorization,
            @RequestHeader(value = "X-API-Key", required = false) String apiKey,
            @RequestHeader(value = HttpHeaders.RANGE, required = false) String rangeHeader,
            @RequestHeader(value = HttpHeaders.IF_RANGE, required = false) String ifRangeHeader) {
        String resolvedCorrelationId = orchestrationService.resolveCorrelationId(correlationId);
        PythonJobClient.StreamedArtifact streamed = orchestrationService.streamArtifact(
                jobId,
                artifactName,
                resolvedCorrelationId,
                authorization,
                apiKey,
                rangeHeader,
                ifRangeHeader
        );

        HttpHeaders responseHeaders = new HttpHeaders();
        for (String headerName : PROXY_DOWNLOAD_HEADERS) {
            List<String> values = streamed.headers().get(headerName);
            if (values != null && !values.isEmpty()) {
                responseHeaders.put(headerName, values);
            }
        }
        if (!responseHeaders.containsKey("X-Correlation-Id")) {
            responseHeaders.set("X-Correlation-Id", resolvedCorrelationId);
        }

        return ResponseEntity.status(streamed.statusCode())
                .headers(responseHeaders)
                .body(streamed.body());
    }

    private static HttpHeaders buildCorrelationHeader(HttpHeaders upstreamHeaders, String fallbackCorrelationId) {
        HttpHeaders out = new HttpHeaders();
        String upstreamCorr = upstreamHeaders != null ? upstreamHeaders.getFirst("X-Correlation-Id") : null;
        out.set("X-Correlation-Id", StringUtils.hasText(upstreamCorr) ? upstreamCorr : fallbackCorrelationId);
        return out;
    }
}
