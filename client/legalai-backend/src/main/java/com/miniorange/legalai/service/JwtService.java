package com.miniorange.legalai.service;


import java.util.Date;
import javax.crypto.SecretKey;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import com.miniorange.legalai.entity.User;
import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;

@Service
public class JwtService {

    @Value("${jwt.secret}")
    private String jwtSecret;

    @Value("${jwt.expiration}")
    private Long expiration;

    /** Internal service-to-service tokens are short-lived — only need to survive one outbound call. */
    private static final long INTERNAL_TOKEN_TTL_MS = 5 * 60 * 1000;

    private SecretKey getSigninKey() {
        return Keys.hmacShaKeyFor(jwtSecret.getBytes());
    }

    private Claims getClaims(String token) {
        return Jwts.parser()
                .verifyWith(getSigninKey())
                .build()
                .parseSignedClaims(token)
                .getPayload();
    }

    private boolean isTokenExpired(String token) {
        return getClaims(token).getExpiration().before(new Date());
    }

    public String generateToken(User user) {
        return Jwts.builder()
                .subject(user.getEmailId())
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + expiration))
                .signWith(getSigninKey())
                .compact();
    }

    public String extractSubject(String token) {
        return getClaims(token).getSubject();
    }

    public boolean isTokenValid(String token, String subject) {
        return !isTokenExpired(token)
            && extractSubject(token).equals(subject);
    }

    /**
     * Mints a short-lived Bearer token for Java -> Python service calls
     * (legal-ai-platform, document-mcp). Deliberately a SEPARATE token shape
     * from {@link #generateToken}: the browser-facing cookie JWT's subject is
     * the user's email (JwtAuthFilter looks users up by email), but the
     * Python services' shared-secret auth (see legal_ai_platform/auth/jwt.py,
     * mcp/*_server/auth.py) expects {sub=user_id, email, role, tenant_id}.
     * Signed with the same jwt.secret so it validates on every internal service.
     */
    public String generateInternalServiceToken(String userId, String tenantId) {
        return Jwts.builder()
                .subject(userId)
                // Email is informational on the Python side only (never used for
                // authorization) — synthesized the same way Python's own service-mode
                // fallback does (legal_ai_platform/auth/dependencies.py) rather than
                // threading a real email address through every internal call site.
                .claim("email", userId + "@internal")
                .claim("role", "tenant_user")
                .claim("tenant_id", tenantId)
                .issuedAt(new Date())
                .expiration(new Date(System.currentTimeMillis() + INTERNAL_TOKEN_TTL_MS))
                // Explicit HS256: signWith(Key) alone auto-selects the strongest HMAC
                // variant the key's byte length supports (Keys.hmacShaKeyFor bumps to
                // HS384/HS512 past 48/64 bytes), but every Python verifier pins
                // jwt.decode(..., algorithms=["HS256"]) and rejects anything else.
                .signWith(getSigninKey(), Jwts.SIG.HS256)
                .compact();
    }

}
