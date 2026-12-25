package com.moodsync.backend.client;

import com.moodsync.backend.config.PythonEngineProperties;
import com.moodsync.backend.dto.PythonHealthResponse;
import com.moodsync.backend.dto.PythonReadyResponse;
import com.moodsync.backend.exception.PythonEngineUnavailableException;
import java.time.Duration;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.client.WebClientResponseException;

@Component
public class PythonEngineClient {

    private final WebClient webClient;
    private final PythonEngineProperties properties;

    public PythonEngineClient(WebClient pythonEngineWebClient, PythonEngineProperties properties) {
        this.webClient = pythonEngineWebClient;
        this.properties = properties;
    }

    public PythonHealthResponse fetchHealth() {
        try {
            PythonHealthResponse response = webClient.get()
                    .uri("/health")
                    .retrieve()
                    .bodyToMono(PythonHealthResponse.class)
                    .timeout(Duration.ofMillis(properties.getTimeoutMs()))
                    .block();
            if (response == null) {
                throw new PythonEngineUnavailableException(
                        "Python audio engine returned an empty /health response.");
            }
            return response;
        } catch (PythonEngineUnavailableException ex) {
            throw ex;
        } catch (WebClientResponseException ex) {
            throw new PythonEngineUnavailableException(
                    "Python audio engine /health returned HTTP " + ex.getStatusCode().value(), ex);
        } catch (Exception ex) {
            throw new PythonEngineUnavailableException(
                    "Unable to reach Python audio engine at " + properties.getBaseUrl() + "/health: " + ex.getMessage(),
                    ex);
        }
    }

    public PythonReadyResponse fetchReady() {
        try {
            PythonReadyResponse response = webClient.get()
                    .uri("/ready")
                    .retrieve()
                    .bodyToMono(PythonReadyResponse.class)
                    .timeout(Duration.ofMillis(properties.getTimeoutMs()))
                    .block();
            if (response == null) {
                throw new PythonEngineUnavailableException(
                        "Python audio engine returned an empty /ready response.");
            }
            return response;
        } catch (PythonEngineUnavailableException ex) {
            throw ex;
        } catch (WebClientResponseException ex) {
            throw new PythonEngineUnavailableException(
                    "Python audio engine /ready returned HTTP " + ex.getStatusCode().value(), ex);
        } catch (Exception ex) {
            throw new PythonEngineUnavailableException(
                    "Unable to reach Python audio engine at " + properties.getBaseUrl() + "/ready: " + ex.getMessage(),
                    ex);
        }
    }
}
