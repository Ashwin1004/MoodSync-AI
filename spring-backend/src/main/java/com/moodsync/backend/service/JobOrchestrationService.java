package com.moodsync.backend.service;

import com.moodsync.backend.client.PythonJobClient;
import com.moodsync.backend.config.PythonEngineProperties;
import com.moodsync.backend.dto.CreateMusicJobRequest;
import com.moodsync.backend.dto.CreateMusicJobResponse;
import com.moodsync.backend.dto.JobStatusResponse;
import com.moodsync.backend.exception.BadRequestException;
import java.util.Set;
import java.util.UUID;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

@Service
public class JobOrchestrationService {

    private static final Set<String> ALLOWED_ARTIFACTS = Set.of(
            "mix_wav",
            "mix_mp3",
            "drums",
            "bass",
            "guitar",
            "piano",
            "harmony",
            "vocals_residual",
            "manifest"
    );

    private final PythonJobClient pythonJobClient;
    private final PythonEngineProperties properties;

    public JobOrchestrationService(PythonJobClient pythonJobClient, PythonEngineProperties properties) {
        this.pythonJobClient = pythonJobClient;
        this.properties = properties;
    }

    public String resolveCorrelationId(String incomingCorrelationId) {
        if (!StringUtils.hasText(incomingCorrelationId)) {
            return UUID.randomUUID().toString();
        }
        String trimmed = incomingCorrelationId.trim();
        if (containsControlChars(trimmed) || trimmed.length() > 64) {
            throw new BadRequestException("INVALID_HEADER", "X-Correlation-Id must be <= 64 safe characters.");
        }
        return trimmed;
    }

    public PythonJobClient.JobClientResponse<CreateMusicJobResponse> submitJob(
            CreateMusicJobRequest request,
            String correlationId,
            String idempotencyKey,
            String authorization,
            String apiKey) {
        String normalizedIdempotency = sanitizeOptionalHeader("Idempotency-Key", idempotencyKey, 128);
        return pythonJobClient.submitJob(
                request.normalizedForUpstream(),
                correlationId,
                normalizedIdempotency,
                authorization,
                apiKey
        );
    }

    public PythonJobClient.JobClientResponse<JobStatusResponse> getJobStatus(
            String jobId,
            String correlationId,
            String authorization,
            String apiKey,
            String publicBaseUrl) {
        validateJobId(jobId);
        PythonJobClient.JobClientResponse<JobStatusResponse> upstream =
                pythonJobClient.getJobStatus(jobId, correlationId, authorization, apiKey);
        JobStatusResponse body = upstream.body() != null
                ? upstream.body().withRewrittenResultUrls(properties.getBaseUrl(), publicBaseUrl)
                : null;
        return new PythonJobClient.JobClientResponse<>(upstream.statusCode(), upstream.headers(), body);
    }

    public PythonJobClient.JobClientResponse<CreateMusicJobResponse> retryJob(
            String jobId,
            String correlationId,
            String authorization,
            String apiKey) {
        validateJobId(jobId);
        return pythonJobClient.retryJob(jobId, correlationId, authorization, apiKey);
    }

    public PythonJobClient.StreamedArtifact streamArtifact(
            String jobId,
            String artifactName,
            String correlationId,
            String authorization,
            String apiKey,
            String rangeHeader,
            String ifRangeHeader) {
        validateJobId(jobId);
        if (!StringUtils.hasText(artifactName) || !ALLOWED_ARTIFACTS.contains(artifactName)) {
            throw new BadRequestException(
                    "INVALID_ARTIFACT_NAME",
                    "Invalid artifact name '" + artifactName + "'. Allowed artifacts: " + String.join(", ", ALLOWED_ARTIFACTS)
            );
        }
        String safeRange = sanitizeOptionalHeader("Range", rangeHeader, 128);
        String safeIfRange = sanitizeOptionalHeader("If-Range", ifRangeHeader, 128);
        return pythonJobClient.streamArtifact(
                jobId,
                artifactName,
                correlationId,
                authorization,
                apiKey,
                safeRange,
                safeIfRange
        );
    }

    private void validateJobId(String jobId) {
        if (!StringUtils.hasText(jobId)
                || jobId.length() > 128
                || containsControlChars(jobId)
                || jobId.contains("/")
                || jobId.contains("\\")
                || jobId.contains("..")) {
            throw new BadRequestException("INVALID_JOB_ID", "Invalid job_id format.");
        }
    }

    private static String sanitizeOptionalHeader(String name, String value, int maxLength) {
        if (!StringUtils.hasText(value)) {
            return null;
        }
        String trimmed = value.trim();
        if (containsControlChars(trimmed) || trimmed.length() > maxLength) {
            throw new BadRequestException(
                    "INVALID_HEADER",
                    name + " header exceeds max length (" + maxLength + ") or contains control characters."
            );
        }
        return trimmed;
    }

    private static boolean containsControlChars(String value) {
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c < 0x20 || c == 0x7F) {
                return true;
            }
        }
        return false;
    }
}
