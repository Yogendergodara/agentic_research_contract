package com.miniorange.legalai.storage;

import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.io.InputStream;

/**
 * Abstraction over file storage backends.
 * Swap LocalStorageService → MinioStorageService without touching business logic.
 */
public interface StorageService {

    /**
     * Persist a file and return its storage key (opaque path/key string).
     * @param namespace  tenant ID or user ID — used as the top-level bucket prefix
     * @param category   e.g. "contracts", "knowledge", "chat-attachments"
     * @param file       the uploaded multipart file
     */
    String store(String namespace, String category, MultipartFile file) throws IOException;

    /** Open a stored file for reading. */
    InputStream load(String storageKey) throws IOException;

    /** Permanently delete a stored file. */
    void delete(String storageKey) throws IOException;

    /** Resolve the public/internal URL for a storage key (used in normalized payload). */
    String toUrl(String storageKey);
}
