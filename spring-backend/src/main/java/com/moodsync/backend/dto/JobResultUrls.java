package com.moodsync.backend.dto;

import com.fasterxml.jackson.annotation.JsonProperty;

public record JobResultUrls(
        @JsonProperty("mix_wav") String mixWav,
        @JsonProperty("mix_mp3") String mixMp3,
        String drums,
        String bass,
        String guitar,
        String piano,
        String harmony,
        @JsonProperty("vocals_residual") String vocalsResidual,
        String manifest
) {

    public JobResultUrls withRewrittenBaseUrl(String fromBaseUrl, String toBaseUrl) {
        if (toBaseUrl == null || toBaseUrl.isBlank()) {
            return this;
        }
        return new JobResultUrls(
                rewrite(mixWav, fromBaseUrl, toBaseUrl),
                rewrite(mixMp3, fromBaseUrl, toBaseUrl),
                rewrite(drums, fromBaseUrl, toBaseUrl),
                rewrite(bass, fromBaseUrl, toBaseUrl),
                rewrite(guitar, fromBaseUrl, toBaseUrl),
                rewrite(piano, fromBaseUrl, toBaseUrl),
                rewrite(harmony, fromBaseUrl, toBaseUrl),
                rewrite(vocalsResidual, fromBaseUrl, toBaseUrl),
                rewrite(manifest, fromBaseUrl, toBaseUrl)
        );
    }

    private static String rewrite(String rawUrl, String fromBaseUrl, String toBaseUrl) {
        if (rawUrl == null || rawUrl.isBlank()) {
            return rawUrl;
        }
        String normalizedTo = toBaseUrl.replaceAll("/+$", "");
        if (fromBaseUrl != null && !fromBaseUrl.isBlank()) {
            String normalizedFrom = fromBaseUrl.replaceAll("/+$", "");
            if (rawUrl.startsWith(normalizedFrom + "/")) {
                return normalizedTo + rawUrl.substring(normalizedFrom.length());
            }
        }
        if (rawUrl.startsWith("/")) {
            return normalizedTo + rawUrl;
        }
        return rawUrl;
    }
}
