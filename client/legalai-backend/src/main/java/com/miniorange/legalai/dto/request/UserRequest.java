package com.miniorange.legalai.dto.request;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class UserRequest {
    private String username;
    private String firstname;
    private String lastname;
    private String emailId;
    private String password;
    private String tenantId;
    private String orgName;
}
