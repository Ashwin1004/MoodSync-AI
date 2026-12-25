package com.moodsync.backend.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.databind.annotation.JsonDeserialize;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;

public record JobStatusResponse(
        @JsonProperty("job_id") String jobId,
        String status,
        @JsonProperty("processing_status") String processingStatus,
        @JsonProperty("validation_status") String validationStatus,
        @JsonProperty("validation_passed") Boolean validationPassed,
        @JsonProperty("technical_validation_passed") Boolean technicalValidationPassed,
        @JsonProperty("stem_separation_passed") Boolean stemSeparationPassed,
        @JsonProperty("source_presence_passed") Boolean sourcePresencePassed,
        @JsonProperty("prompt_fidelity_passed") Boolean promptFidelityPassed,
        @JsonProperty("vocal_compliance_passed") Boolean vocalCompliancePassed,
        @JsonProperty("requested_instruments") List<String> requestedInstruments,
        @JsonProperty("detected_instruments") List<String> detectedInstruments,
        @JsonProperty("missing_required_instruments") List<String> missingRequiredInstruments,
        @JsonProperty("instrument_presence_checks") List<Map<String, Object>> instrumentPresenceChecks,
        @JsonProperty("validation_errors") List<String> validationErrors,
        @JsonProperty("validation_checks") Map<String, Boolean> validationChecks,
        List<String> warnings,
        Integer progress,
        @JsonDeserialize(using = LenientUtcOffsetDateTimeDeserializer.class)
        @JsonProperty("created_at")
        OffsetDateTime createdAt,
        @JsonDeserialize(using = LenientUtcOffsetDateTimeDeserializer.class)
        @JsonProperty("updated_at")
        OffsetDateTime updatedAt,
        ApiErrorResponse.ErrorDetail error,
        @JsonProperty("result_urls") JobResultUrls resultUrls,
        @JsonProperty("retry_url") String retryUrl
) {

    public JobStatusResponse withRewrittenResultUrls(String fromBaseUrl, String toBaseUrl) {
        if (resultUrls == null) {
            return this;
        }
        return new JobStatusResponse(
                jobId,
                status,
                processingStatus,
                validationStatus,
                validationPassed,
                technicalValidationPassed,
                stemSeparationPassed,
                sourcePresencePassed,
                promptFidelityPassed,
                vocalCompliancePassed,
                requestedInstruments,
                detectedInstruments,
                missingRequiredInstruments,
                instrumentPresenceChecks,
                validationErrors,
                validationChecks,
                warnings,
                progress,
                createdAt,
                updatedAt,
                error,
                resultUrls.withRewrittenBaseUrl(fromBaseUrl, toBaseUrl),
                retryUrl
        );
    }
}
