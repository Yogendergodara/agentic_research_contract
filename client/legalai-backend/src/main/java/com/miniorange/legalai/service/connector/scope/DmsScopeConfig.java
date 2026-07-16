package com.miniorange.legalai.service.connector.scope;

import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.ArrayList;
import java.util.List;

@Data
@NoArgsConstructor
public class DmsScopeConfig {
    // Root path to start crawling from; defaults to repository root
    private String rootPath = "/";
    // Additional folder paths to include
    private List<String> folderPaths = new ArrayList<>();
    // How deep to recurse (0 = unlimited)
    private int maxDepth = 0;
}
