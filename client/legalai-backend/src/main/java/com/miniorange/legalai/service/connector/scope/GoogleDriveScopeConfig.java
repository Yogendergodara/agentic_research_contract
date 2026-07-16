package com.miniorange.legalai.service.connector.scope;

import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.ArrayList;
import java.util.List;

@Data
@NoArgsConstructor
public class GoogleDriveScopeConfig {
    // Empty list = all accessible drives and My Drive
    private List<String> folderIds = new ArrayList<>();
    private boolean includeSharedDrives = true;
}
