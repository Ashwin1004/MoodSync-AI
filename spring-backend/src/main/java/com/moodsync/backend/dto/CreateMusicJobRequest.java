package com.moodsync.backend.dto;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.AssertTrue;
import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.net.InetAddress;
import java.net.URI;
import java.net.UnknownHostException;
import java.util.Locale;

@JsonInclude(JsonInclude.Include.NON_NULL)
public record CreateMusicJobRequest(
        @NotBlank(message = "prompt is required")
        @Size(max = 2000, message = "prompt must be at most 2000 characters")
        String prompt,

        @NotNull(message = "duration_seconds is required")
        @DecimalMin(value = "3.0", message = "duration_seconds must be at least 3.0")
        @DecimalMax(value = "600.0", message = "duration_seconds must be at most 600.0")
        @JsonProperty("duration_seconds")
        Double durationSeconds,

        Boolean instrumental,

        @DecimalMin(value = "40.0", message = "requested_bpm must be at least 40.0")
        @DecimalMax(value = "210.0", message = "requested_bpm must be at most 210.0")
        @JsonProperty("requested_bpm")
        Double requestedBpm,

        @Size(min = 1, max = 32, message = "requested_key must be between 1 and 32 characters")
        @JsonProperty("requested_key")
        String requestedKey,

        @JsonProperty("callback_url")
        String callbackUrl
) {

    @AssertTrue(message = "prompt must contain at least 2 non-whitespace characters")
    public boolean isPromptTrimmedValid() {
        return prompt == null || prompt.trim().length() >= 2;
    }

    @AssertTrue(message = "callback_url must be a valid public http or https URL")
    public boolean isCallbackUrlValid() {
        if (callbackUrl == null || callbackUrl.isBlank()) {
            return true;
        }
        try {
            URI parsed = URI.create(callbackUrl.trim());
            String scheme = parsed.getScheme();
            String host = parsed.getHost();
            if (scheme == null
                    || (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https"))
                    || host == null
                    || host.isBlank()) {
                return false;
            }
            return !isDisallowedCallbackHost(host);
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    private static boolean isDisallowedCallbackHost(String rawHost) {
        String host = rawHost.toLowerCase(Locale.ROOT).replaceAll("^\\[|\\]$", "");
        if (host.equals("localhost")
                || host.equals("0.0.0.0")
                || host.equals("::1")
                || host.equals("metadata.google.internal")
                || host.endsWith(".local")
                || host.endsWith(".internal")
                || host.endsWith(".localhost")) {
            return true;
        }
        // Inspect numeric IP literals cleanly offline (no external DNS call)
        boolean looksLikeIpLiteral = host.matches("^[0-9.]+$") || host.contains(":");
        if (looksLikeIpLiteral) {
            try {
                InetAddress addr = InetAddress.getByName(host);
                return addr.isAnyLocalAddress()
                        || addr.isLoopbackAddress()
                        || addr.isLinkLocalAddress()
                        || addr.isSiteLocalAddress()
                        || addr.isMulticastAddress();
            } catch (UnknownHostException ex) {
                return true;
            }
        }
        return false;
    }

    public CreateMusicJobRequest normalizedForUpstream() {
        boolean resolvedInstrumental = instrumental == null || instrumental;
        String resolvedCallback = (callbackUrl == null || callbackUrl.isBlank()) ? null : callbackUrl.trim();
        return new CreateMusicJobRequest(
                prompt == null ? null : prompt.trim(),
                durationSeconds,
                resolvedInstrumental,
                requestedBpm,
                requestedKey,
                resolvedCallback
        );
    }
}
