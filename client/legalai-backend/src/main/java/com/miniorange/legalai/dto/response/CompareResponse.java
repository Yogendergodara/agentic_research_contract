package com.miniorange.legalai.dto.response;

import lombok.AllArgsConstructor;
import lombok.Getter;
import lombok.Setter;

import java.util.List;

@Getter
@Setter
@AllArgsConstructor
public class CompareResponse {
    private DeltaResult delta;
    private String summary;

    @Getter
    @Setter
    @AllArgsConstructor
    public static class DeltaResult {
        private List<String> added;
        private List<String> removed;
        private List<ChangedClause> changed;
    }

    @Getter
    @Setter
    @AllArgsConstructor
    public static class ChangedClause {
        private String original;
        private String revised;
        private String clauseRef;
    }
}
