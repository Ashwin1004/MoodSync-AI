package com.moodsync.backend;

import com.moodsync.backend.config.PythonEngineProperties;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.EnableConfigurationProperties;

@SpringBootApplication
@EnableConfigurationProperties(PythonEngineProperties.class)
public class MoodSyncBackendApplication {

    public static void main(String[] args) {
        SpringApplication.run(MoodSyncBackendApplication.class, args);
    }
}
