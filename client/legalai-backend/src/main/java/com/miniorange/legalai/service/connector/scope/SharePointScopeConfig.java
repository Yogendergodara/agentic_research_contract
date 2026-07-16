package com.miniorange.legalai.service.connector.scope;

import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.ArrayList;
import java.util.List;

@Data
@NoArgsConstructor
public class SharePointScopeConfig {
    // Empty list = all accessible sites
    private List<String> siteIds = new ArrayList<>();
    // Empty list = all document libraries within selected sites
    private List<String> libraryIds = new ArrayList<>();
    // Optional folder path filter e.g. "/Shared Documents/Legal"
    private List<String> folderPaths = new ArrayList<>();
}
