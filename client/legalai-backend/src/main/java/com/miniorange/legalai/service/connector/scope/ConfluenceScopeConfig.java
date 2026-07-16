package com.miniorange.legalai.service.connector.scope;

import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.ArrayList;
import java.util.List;

@Data
@NoArgsConstructor
public class ConfluenceScopeConfig {
    // Empty list = all spaces
    private List<String> spaceKeys = new ArrayList<>();
    // Labels on pages to exclude from indexing
    private List<String> excludedLabels = new ArrayList<>();
}
