package com.miniorange.legalai.controller;

import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.entity.UserTenantRole;
import com.miniorange.legalai.entity.enums.UserLicense;
import com.miniorange.legalai.util.LicenseUtils;
import com.miniorange.legalai.entity.enums.UserStatus;
import com.miniorange.legalai.repository.RoleRepository;
import com.miniorange.legalai.repository.TenantRepository;
import com.miniorange.legalai.repository.UserRepository;
import com.miniorange.legalai.repository.UserTenantRoleRepository;
import com.miniorange.legalai.service.UserService;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.nio.file.*;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

@RestController
@RequestMapping("/organization")
public class OrganizationController {

    private final UserService userService;
    private final UserRepository userRepository;
    private final UserTenantRoleRepository utrRepository;
    private final RoleRepository roleRepository;
    private final PasswordEncoder passwordEncoder;
    private final TenantRepository tenantRepository;

    @Value("${app.upload.dir:uploads}")
    private String uploadDir;

    public OrganizationController(
        UserService userService,
        UserRepository userRepository,
        UserTenantRoleRepository utrRepository,
        RoleRepository roleRepository,
        PasswordEncoder passwordEncoder,
        TenantRepository tenantRepository
    ) {
        this.userService      = userService;
        this.userRepository   = userRepository;
        this.utrRepository    = utrRepository;
        this.roleRepository   = roleRepository;
        this.passwordEncoder  = passwordEncoder;
        this.tenantRepository = tenantRepository;
    }

    // ── Members ───────────────────────────────────────────────────────────────────

    @GetMapping("/members")
    public ResponseEntity<List<MemberResponse>> listMembers(Authentication auth) {
        User caller = (User) auth.getPrincipal();
        Tenant tenant = caller.getTenant();
        if (tenant == null) return ResponseEntity.ok(List.of());

        List<MemberResponse> members = userService.getAllUsersByTenant(tenant)
            .stream()
            .map(u -> new MemberResponse(
                u.getId(),
                u.getFirstname(),
                u.getLastname(),
                u.getEmailId(),
                LicenseUtils.resolve(u),
                u.getId().equals(caller.getId())
            ))
            .toList();
        return ResponseEntity.ok(members);
    }

    @PostMapping("/members")
    @Transactional
    public ResponseEntity<?> addMember(@RequestBody Map<String, String> body, Authentication auth) {
        User caller = (User) auth.getPrincipal();
        Tenant tenant = caller.getTenant();
        if (tenant == null) {
            return ResponseEntity.badRequest().body(Map.of("message", "You are not part of an organization."));
        }

        String email = body.get("email");
        if (email == null || email.isBlank()) {
            return ResponseEntity.badRequest().body(Map.of("message", "Email is required."));
        }

        String normalizedEmail = email.trim().toLowerCase();
        User member = userService.getUser(normalizedEmail).orElseGet(() -> {
            User newUser = new User();
            newUser.setEmailId(normalizedEmail);
            newUser.setFirstname(normalizedEmail.split("@")[0]);
            newUser.setPassword(passwordEncoder.encode(UUID.randomUUID().toString()));
            newUser.setStatus(UserStatus.PENDING_VERIFICATION);
            newUser.setEmailVerified(false);
            return userRepository.save(newUser);
        });

        if (member.getId().equals(caller.getId())) {
            return ResponseEntity.badRequest().body(Map.of("message", "You cannot add yourself."));
        }
        if (tenant.equals(member.getTenant())) {
            return ResponseEntity.badRequest().body(Map.of("message", "This user is already a member of your organization."));
        }

        member.setTenant(tenant);
        member.setLicense(null); // license derived from tenant.plan, not stored on user
        userRepository.save(member);

        if (!utrRepository.existsByUserAndTenant(member, tenant)) {
            roleRepository.findByName(com.miniorange.legalai.entity.enums.RoleName.MEMBER).ifPresent(role -> {
                UserTenantRole utr = new UserTenantRole();
                utr.setUser(member);
                utr.setTenant(tenant);
                utr.setRole(role);
                utrRepository.save(utr);
            });
        }

        return ResponseEntity.ok(new MemberResponse(
            member.getId(),
            member.getFirstname(),
            member.getLastname(),
            member.getEmailId(),
            LicenseUtils.resolve(member),
            false
        ));
    }

    @DeleteMapping("/members/{userId}")
    @Transactional
    public ResponseEntity<Void> removeMember(@PathVariable Long userId, Authentication auth) {
        User caller = (User) auth.getPrincipal();
        Tenant tenant = caller.getTenant();
        if (tenant == null) return ResponseEntity.badRequest().build();

        User member = userService.getUserById(userId);
        if (!tenant.equals(member.getTenant())) return ResponseEntity.badRequest().build();
        if (member.getId().equals(caller.getId())) return ResponseEntity.badRequest().build();

        utrRepository.findByUserAndTenant(member, tenant).ifPresent(utrRepository::delete);
        member.setTenant(null);
        member.setLicense(UserLicense.FREE);
        userRepository.save(member);

        return ResponseEntity.noContent().build();
    }

    // ── Logo ──────────────────────────────────────────────────────────────────────

    /** Public — no auth required. <img> tags load this cross-origin. */
    @GetMapping("/logo/{tenantId}")
    public ResponseEntity<byte[]> serveLogo(@PathVariable String tenantId) {
        Path dir = Paths.get(uploadDir, "tenants", tenantId);
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir, "logo.*")) {
            for (Path p : stream) {
                byte[] bytes = Files.readAllBytes(p);
                String ct = Files.probeContentType(p);
                if (ct == null) ct = "image/png";
                return ResponseEntity.ok()
                        .contentType(MediaType.parseMediaType(ct))
                        .cacheControl(CacheControl.maxAge(7, TimeUnit.DAYS).cachePublic())
                        .body(bytes);
            }
        } catch (Exception ignored) {}
        return ResponseEntity.notFound().build();
    }

    @PostMapping("/logo")
    @Transactional
    public ResponseEntity<Void> uploadLogo(
            @RequestParam("file") MultipartFile file,
            Authentication auth) throws IOException {
        User user = (User) auth.getPrincipal();
        Tenant tenant = user.getTenant();
        if (tenant == null) return ResponseEntity.badRequest().build();

        String ct = file.getContentType() != null ? file.getContentType() : "";
        if (!ct.startsWith("image/")) return ResponseEntity.badRequest().build();

        String ext = switch (ct) {
            case "image/jpeg"                    -> ".jpg";
            case "image/gif"                     -> ".gif";
            case "image/svg+xml"                 -> ".svg";
            case "image/webp"                    -> ".webp";
            case "image/x-icon",
                 "image/vnd.microsoft.icon"      -> ".ico";
            default                              -> ".png";
        };

        Path dir = Paths.get(uploadDir, "tenants", tenant.getId());
        Files.createDirectories(dir);

        // Remove any pre-existing logo file
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir, "logo.*")) {
            for (Path p : stream) Files.deleteIfExists(p);
        } catch (Exception ignored) {}

        file.transferTo(dir.resolve("logo" + ext));

        tenant.setLogoUrl("/organization/logo/" + tenant.getId());
        tenantRepository.save(tenant);
        return ResponseEntity.noContent().build();
    }

    @DeleteMapping("/logo")
    @Transactional
    public ResponseEntity<Void> removeLogo(Authentication auth) {
        User user = (User) auth.getPrincipal();
        Tenant tenant = user.getTenant();
        if (tenant == null) return ResponseEntity.badRequest().build();

        Path dir = Paths.get(uploadDir, "tenants", tenant.getId());
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir, "logo.*")) {
            for (Path p : stream) Files.deleteIfExists(p);
        } catch (Exception ignored) {}

        tenant.setLogoUrl(null);
        tenantRepository.save(tenant);
        return ResponseEntity.noContent().build();
    }

    record MemberResponse(Long id, String firstname, String lastname, String email, String license, boolean isYou) {}
}
