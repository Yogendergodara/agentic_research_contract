package com.miniorange.legalai.dto.request;

import lombok.Getter;
import lombok.Setter;

import java.util.List;

@Getter
@Setter
public class ChatStreamRequest {
    private String module;
    private List<Message> messages;
    private List<String> documentIds;
    private String jurisdiction;
    private String url;

    @Getter
    @Setter
    public static class Message {
        private String role;
        private String content;
    }
}
