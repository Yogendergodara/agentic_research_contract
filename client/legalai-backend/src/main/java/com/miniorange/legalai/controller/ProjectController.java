package com.miniorange.legalai.controller;

import com.miniorange.legalai.entity.Project;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.repository.ProjectRepository;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/projects")
public class ProjectController {

    private final ProjectRepository projectRepo;

    public ProjectController(ProjectRepository projectRepo) {
        this.projectRepo = projectRepo;
    }

    @GetMapping
    public ResponseEntity<List<Project>> list(Authentication auth) {
        User user = resolveUser(auth);
        List<Project> projects = user.getTenant() != null
                ? projectRepo.findAllByTenantIdOrderByCreatedAtDesc(user.getTenant().getId())
                : projectRepo.findAllByUserOrderByCreatedAtDesc(user);
        return ResponseEntity.ok(projects);
    }

    @PostMapping
    public ResponseEntity<Project> create(@RequestBody Map<String, String> body, Authentication auth) {
        User user = resolveUser(auth);
        Project project = new Project();
        project.setUser(user);
        project.setTenantId(user.getTenant() != null ? user.getTenant().getId() : null);
        project.setName(body.getOrDefault("name", "Untitled project"));
        project.setDescription(body.get("description"));
        return ResponseEntity.status(201).body(projectRepo.save(project));
    }

    @GetMapping("/{id}")
    public ResponseEntity<Project> get(@PathVariable String id, Authentication auth) {
        User user = resolveUser(auth);
        return projectRepo.findByIdAndUser(id, user)
                .map(ResponseEntity::ok)
                .orElse(ResponseEntity.notFound().build());
    }

    @PatchMapping("/{id}")
    public ResponseEntity<Project> update(@PathVariable String id,
                                          @RequestBody Map<String, String> body,
                                          Authentication auth) {
        User user = resolveUser(auth);
        return projectRepo.findByIdAndUser(id, user).map(p -> {
            if (body.containsKey("name"))        p.setName(body.get("name"));
            if (body.containsKey("description")) p.setDescription(body.get("description"));
            return ResponseEntity.ok(projectRepo.save(p));
        }).orElse(ResponseEntity.notFound().build());
    }

    @DeleteMapping("/{id}")
    public ResponseEntity<Void> delete(@PathVariable String id, Authentication auth) {
        User user = resolveUser(auth);
        var opt = projectRepo.findByIdAndUser(id, user);
        if (opt.isEmpty()) return ResponseEntity.notFound().build();
        projectRepo.delete(opt.get());
        return ResponseEntity.noContent().build();
    }

    private User resolveUser(Authentication auth) {
        return (User) auth.getPrincipal();
    }
}
