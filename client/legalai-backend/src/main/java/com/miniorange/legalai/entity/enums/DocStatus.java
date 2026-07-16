package com.miniorange.legalai.entity.enums;

import com.fasterxml.jackson.annotation.JsonCreator;
import com.fasterxml.jackson.annotation.JsonValue;

public enum DocStatus {
    UPLOADING, PROCESSING, READY, ERROR;

    /** Serialize as uppercase so clients can match READY / PROCESSING / ERROR. */
    @JsonValue
    public String toJson() {
        return name();
    }

    @JsonCreator
    public static DocStatus from(String value) {
        return valueOf(value.toUpperCase());
    }
}
