package com.miniorange.legalai.storage;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Primary;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.util.UUID;

/**
 * Local-disk implementation of StorageService.
 * Storage key format: "{uploadDir}/{namespace}/{category}/{uuid}-{originalName}"
 * Replace with MinioStorageService for production without changing any other code.
 */
@Service
@Primary
public class LocalStorageService implements StorageService {

    @Value("${app.upload.dir:uploads}")
    private String uploadDir;

    @Value("${app.base-url:http://localhost:8080/api/v1}")
    private String baseUrl;

    @Override
    public String store(String namespace, String category, MultipartFile file) throws IOException {
        String originalName = sanitize(file.getOriginalFilename());
        String key = namespace + "/" + category + "/" + UUID.randomUUID() + "-" + originalName;
        Path dest = Paths.get(uploadDir, key);
        Files.createDirectories(dest.getParent());
        Files.copy(file.getInputStream(), dest, StandardCopyOption.REPLACE_EXISTING);
        return key;
    }

    @Override
    public InputStream load(String storageKey) throws IOException {
        return Files.newInputStream(Paths.get(uploadDir, storageKey));
    }

    @Override
    public void delete(String storageKey) throws IOException {
        Files.deleteIfExists(Paths.get(uploadDir, storageKey));
    }

    @Override
    public String toUrl(String storageKey) {
        return baseUrl + "/files/" + storageKey;
    }

    private String sanitize(String name) {
        if (name == null) return "file";
        return name.replaceAll("[^a-zA-Z0-9._-]", "_");
    }
}
