package com.miniorange.legalai.service.connector.scope;

import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.ArrayList;
import java.util.List;

@Data
@NoArgsConstructor
public class OneDriveScopeConfig {
    // Empty list = all accessible folders
    private List<String> folderPaths = new ArrayList<>();
}
