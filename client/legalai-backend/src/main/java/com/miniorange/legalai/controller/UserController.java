package com.miniorange.legalai.controller;

import com.miniorange.legalai.dto.request.UserRequest;
import com.miniorange.legalai.dto.response.UserResponse;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.service.UserService;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/users")
public class UserController {

    private final UserService userService;

    public UserController(UserService userService) {
        this.userService = userService;
    }

    @GetMapping("/{id}")
    public ResponseEntity<UserResponse> getUserById(@PathVariable Long id) {
        return ResponseEntity.ok(toResponse(userService.getUserById(id)));
    }

    @GetMapping("/email/{emailId}")
    public ResponseEntity<UserResponse> getUserByEmail(@PathVariable String emailId) {
        return ResponseEntity.ok(toResponse(userService.getUserByEmail(emailId)));
    }

    @PostMapping
    public ResponseEntity<UserResponse> createUser(@RequestBody UserRequest request) {
        User user = new User();
        user.setFirstname(request.getFirstname());
        user.setLastname(request.getLastname());
        user.setEmailId(request.getEmailId());
        user.setPassword(request.getPassword());
        return ResponseEntity.status(201).body(toResponse(userService.createUser(user)));
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> deleteUser(@PathVariable Long id) {
        userService.deleteUser(id);
        return ResponseEntity.noContent().build();
    }

    private UserResponse toResponse(User user) {
        UserResponse response = new UserResponse();
        response.setId(user.getId());
        response.setFirstname(user.getFirstname());
        response.setLastname(user.getLastname());
        response.setEmailId(user.getEmailId());
        response.setCreatedAt(user.getCreatedAt());
        return response;
    }
}
