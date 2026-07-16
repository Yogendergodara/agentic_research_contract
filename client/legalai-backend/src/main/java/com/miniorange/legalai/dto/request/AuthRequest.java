package com.miniorange.legalai.dto.request;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class AuthRequest {
    private String emailId;
    private String password;
}
