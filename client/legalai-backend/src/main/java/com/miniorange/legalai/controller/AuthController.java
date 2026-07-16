package com.miniorange.legalai.controller;

import com.miniorange.legalai.dto.request.AuthRequest;
import com.miniorange.legalai.dto.request.UpdateProfileRequest;
import com.miniorange.legalai.dto.request.UserRequest;
import com.miniorange.legalai.dto.response.AuthResponse;
import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.enums.UserStatus;
import com.miniorange.legalai.util.LicenseUtils;
import com.miniorange.legalai.repository.TenantRepository;
import com.miniorange.legalai.service.JwtService;
import com.miniorange.legalai.service.UserService;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.ResponseEntity;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/auth")
public class AuthController {

    private final UserService userService;
    private final JwtService jwtService;
    private final PasswordEncoder passwordEncoder;
    private final AuthenticationManager authenticationManager;
    private final TenantRepository tenantRepository;

    @Value("${jwt.expiration:86400000}")
    private long jwtExpiration;

    @Value("${cookie.secure:false}")
    private boolean cookieSecure;

    public AuthController(UserService userService,
                          JwtService jwtService,
                          PasswordEncoder passwordEncoder,
                          AuthenticationManager authenticationManager,
                          TenantRepository tenantRepository) {
        this.userService = userService;
        this.jwtService = jwtService;
        this.passwordEncoder = passwordEncoder;
        this.authenticationManager = authenticationManager;
        this.tenantRepository = tenantRepository;
    }

    @Transactional
    @PostMapping("/register")
    public ResponseEntity<AuthResponse> register(@RequestBody UserRequest request, HttpServletResponse response) {
        User user = new User();
        user.setFirstname(request.getFirstname());
        user.setLastname(request.getLastname());
        user.setEmailId(request.getEmailId());
        user.setPassword(passwordEncoder.encode(request.getPassword()));
        user.setStatus(UserStatus.ACTIVE);
        user.setEmailVerified(true);

        if (request.getOrgName() != null && !request.getOrgName().isBlank()) {
            Tenant tenant = new Tenant();
            tenant.setName(request.getOrgName());
            Tenant savedTenant = tenantRepository.save(tenant);
            user.setTenant(savedTenant);
            user.setLicense(null); // org member — effective license from tenant.plan
        } else {
            // Solo users need a personal tenant for policy folders / knowledge base APIs.
            Tenant personal = new Tenant();
            String label = request.getFirstname() != null && !request.getFirstname().isBlank()
                    ? request.getFirstname().trim() + "'s Workspace"
                    : "Personal Workspace";
            personal.setName(label);
            user.setTenant(tenantRepository.save(personal));
        }

        User savedUser = userService.createUser(user);
        return ResponseEntity.status(201).body(issueToken(savedUser, response));
    }

    @PostMapping("/login")
    public ResponseEntity<AuthResponse> login(@RequestBody AuthRequest request, HttpServletResponse response) {
        authenticationManager.authenticate(
                new UsernamePasswordAuthenticationToken(request.getEmailId(), request.getPassword())
        );
        User user = userService.getUserByEmail(request.getEmailId());
        return ResponseEntity.ok(issueToken(user, response));
    }

    @PostMapping("/logout")
    public ResponseEntity<Void> logout(HttpServletResponse response) {
        Cookie cookie = new Cookie("access_token", "");
        cookie.setHttpOnly(true);
        cookie.setPath("/");
        cookie.setMaxAge(0);
        cookie.setAttribute("SameSite", "Lax");
        response.addCookie(cookie);
        return ResponseEntity.ok().build();
    }

    @GetMapping("/me")
    public ResponseEntity<AuthResponse> me(Authentication authentication) {
        User user = (User) authentication.getPrincipal();
        return ResponseEntity.ok(toAuthResponse(user));
    }

    @PatchMapping("/me")
    public ResponseEntity<AuthResponse> updateMe(@RequestBody UpdateProfileRequest request,
                                                  Authentication authentication) {
        User user = (User) authentication.getPrincipal();
        if (request.getFirstname() != null && !request.getFirstname().isBlank()) {
            user.setFirstname(request.getFirstname());
        }
        if (request.getLastname() != null) {
            user.setLastname(request.getLastname());
        }
        User updated = userService.updateUser(user);
        return ResponseEntity.ok(toAuthResponse(updated));
    }

    @DeleteMapping("/me")
    public ResponseEntity<Void> deleteMe(Authentication authentication, HttpServletResponse response) {
        User user = (User) authentication.getPrincipal();
        userService.deleteAccount(user);
        // Expire the auth cookie immediately so the client is logged out
        Cookie cookie = new Cookie("access_token", "");
        cookie.setHttpOnly(true);
        cookie.setPath("/");
        cookie.setMaxAge(0);
        cookie.setAttribute("SameSite", "Lax");
        response.addCookie(cookie);
        return ResponseEntity.noContent().build();
    }

    // Issues a new JWT cookie and returns the user response
    private AuthResponse issueToken(User user, HttpServletResponse response) {
        String token = jwtService.generateToken(user);
        Cookie cookie = new Cookie("access_token", token);
        cookie.setHttpOnly(true);
        cookie.setSecure(cookieSecure);
        cookie.setPath("/");
        cookie.setMaxAge((int) (jwtExpiration / 1000));
        cookie.setAttribute("SameSite", "Lax");
        response.addCookie(cookie);
        return toAuthResponse(user);
    }

    // Builds the AuthResponse DTO without touching cookies
    private AuthResponse toAuthResponse(User user) {
        String name = user.getFirstname() + (user.getLastname() != null ? " " + user.getLastname() : "");
        String license = LicenseUtils.resolve(user);
        String tenantName = user.getTenant() != null ? user.getTenant().getName() : null;
        String logoUrl = user.getTenant() != null ? user.getTenant().getLogoUrl() : null;
        AuthResponse response = new AuthResponse(String.valueOf(user.getId()), name.trim(), user.getEmailId(), "user", license, tenantName);
        response.setLogoUrl(logoUrl);
        return response;
    }
}
