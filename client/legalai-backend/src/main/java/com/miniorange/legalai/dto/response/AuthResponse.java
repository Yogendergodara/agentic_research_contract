package com.miniorange.legalai.dto.response;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class AuthResponse {
    private String id;
    private String name;
    private String email;
    private String role;
    private String license;
    private String tenantName;
    private String logoUrl;

    public AuthResponse(String id, String name, String email, String role, String license, String tenantName) {
        this.id = id;
        this.name = name;
        this.email = email;
        this.role = role;
        this.license = license;
        this.tenantName = tenantName;
    }
}
