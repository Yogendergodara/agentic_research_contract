package com.miniorange.legalai.entity.enums;

public enum AuditAction {
    // Contracts
    DOCUMENT_UPLOAD,
    DOCUMENT_DELETE,
    // Policy Library
    POLICY_UPLOAD,
    POLICY_DELETE,
    FOLDER_CREATE,
    FOLDER_DELETE,
    // Knowledge connectors
    SOURCE_CONNECT,
    SOURCE_DISCONNECT,
    SOURCE_DELETE,
    SOURCE_SYNC,
    // Chat
    CHAT_QUERY,
    // Auth
    USER_LOGIN,
    USER_LOGOUT,
    // Compliance
    DATA_PURGE,
}
