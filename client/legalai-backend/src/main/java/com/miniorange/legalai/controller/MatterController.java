package com.miniorange.legalai.controller;

import com.miniorange.legalai.entity.Matter;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.repository.MatterRepository;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/matters")
public class MatterController {

    private final MatterRepository matterRepo;

    public MatterController(MatterRepository matterRepo) {
        this.matterRepo = matterRepo;
    }

    @GetMapping
    public ResponseEntity<List<Matter>> list(Authentication auth) {
        User user = resolveUser(auth);
        List<Matter> matters = user.getTenant() != null
                ? matterRepo.findAllByTenantIdOrderByCreatedAtDesc(user.getTenant().getId())
                : matterRepo.findAllByUserOrderByCreatedAtDesc(user);
        return ResponseEntity.ok(matters);
    }

    @PostMapping
    public ResponseEntity<Matter> create(@RequestBody Map<String, String> body, Authentication auth) {
        User user = resolveUser(auth);
        Matter matter = new Matter();
        matter.setUser(user);
        matter.setTenantId(user.getTenant() != null ? user.getTenant().getId() : null);
        matter.setTitle(body.getOrDefault("title", "Untitled matter"));
        matter.setDescription(body.get("description"));
        matter.setClientName(body.get("clientName"));
        matter.setMatterNumber(body.get("matterNumber"));
        return ResponseEntity.status(201).body(matterRepo.save(matter));
    }

    @GetMapping("/{id}")
    public ResponseEntity<Matter> get(@PathVariable String id, Authentication auth) {
        User user = resolveUser(auth);
        return matterRepo.findByIdAndUser(id, user)
                .map(ResponseEntity::ok)
                .orElse(ResponseEntity.notFound().build());
    }

    @PatchMapping("/{id}")
    public ResponseEntity<Matter> update(@PathVariable String id,
                                         @RequestBody Map<String, String> body,
                                         Authentication auth) {
        User user = resolveUser(auth);
        return matterRepo.findByIdAndUser(id, user).map(m -> {
            if (body.containsKey("title"))        m.setTitle(body.get("title"));
            if (body.containsKey("description"))  m.setDescription(body.get("description"));
            if (body.containsKey("status"))       m.setStatus(body.get("status"));
            if (body.containsKey("clientName"))   m.setClientName(body.get("clientName"));
            if (body.containsKey("matterNumber")) m.setMatterNumber(body.get("matterNumber"));
            return ResponseEntity.ok(matterRepo.save(m));
        }).orElse(ResponseEntity.notFound().build());
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> delete(@PathVariable String id, Authentication auth) {
        User user = resolveUser(auth);
        var opt = matterRepo.findByIdAndUser(id, user);
        if (opt.isEmpty()) return ResponseEntity.notFound().build();
        matterRepo.delete(opt.get());
        return ResponseEntity.noContent().build();
    }

    private User resolveUser(Authentication auth) {
        return (User) auth.getPrincipal();
    }
}
