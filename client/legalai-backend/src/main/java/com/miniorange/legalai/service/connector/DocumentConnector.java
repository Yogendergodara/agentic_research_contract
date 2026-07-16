package com.miniorange.legalai.service.connector;

import com.miniorange.legalai.entity.ConnectorRegistration;

import java.util.List;

/**
 * Contract all connector implementations must fulfil.
 * Each implementation handles one ConnectorType.
 */
public interface DocumentConnector {

    /**
     * Fetch documents changed since the last sync cursor.
     * On first sync, deltaToken is null — return all documents within scope.
     *
     * @param registration the connected source configuration
     * @param accessToken  fresh OAuth access token (already refreshed by caller)
     * @param deltaToken   opaque cursor from the previous sync, or null for initial sync
     * @return list of changed/deleted documents
     */
    List<ConnectorDocument> fetchChanges(ConnectorRegistration registration,
                                         String accessToken,
                                         String deltaToken);

    /**
     * Returns the new delta cursor after {@link #fetchChanges} completes.
     * Must be called after fetchChanges and before the next sync.
     */
    String getNewDeltaToken();

    /**
     * Register a push webhook with the provider so changes arrive without polling.
     * No-op for connectors that only support polling (DMS).
     */
    void registerWebhook(ConnectorRegistration registration, String accessToken);
}
