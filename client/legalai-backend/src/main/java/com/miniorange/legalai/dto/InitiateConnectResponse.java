package com.miniorange.legalai.dto;

import lombok.Builder;
import lombok.Getter;

@Getter
@Builder
public class InitiateConnectResponse {
    // Populated for OAuth connectors (Confluence, SharePoint, Google Drive, OneDrive)
    private final String oauthUrl;
    // Populated for DMS connector (API key based)
    private final String registrationId;
    private final String status;
}
