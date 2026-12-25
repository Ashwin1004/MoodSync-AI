package com.moodsync.backend.dto;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.fasterxml.jackson.databind.annotation.JsonDeserialize;
import java.time.OffsetDateTime;

public record CreateMusicJobResponse(
        @JsonProperty("job_id") String jobId,
        String status,
        @JsonDeserialize(using = LenientUtcOffsetDateTimeDeserializer.class)
        @JsonProperty("created_at")
        OffsetDateTime createdAt,
        @JsonProperty("status_url") String statusUrl
) {
}
