package com.miniorange.legalai.service;

import com.miniorange.legalai.entity.Tenant;
import com.miniorange.legalai.entity.User;
import com.miniorange.legalai.exception.UserAlreadyExistsException;
import com.miniorange.legalai.exception.UserNotFoundException;
import com.miniorange.legalai.repository.DocumentRepository;
import com.miniorange.legalai.repository.MatterRepository;
import com.miniorange.legalai.repository.ProjectRepository;
import com.miniorange.legalai.repository.ResearchSessionRepository;
import com.miniorange.legalai.repository.UserRepository;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;

@Service
public class UserService implements UserDetailsService {

    private final UserRepository            userRepository;
    private final DocumentRepository        documentRepository;
    private final ProjectRepository         projectRepository;
    private final MatterRepository          matterRepository;
    private final ResearchSessionRepository sessionRepository;

    public UserService(
        UserRepository userRepository,
        DocumentRepository documentRepository,
        ProjectRepository projectRepository,
        MatterRepository matterRepository,
        ResearchSessionRepository sessionRepository
    ) {
        this.userRepository     = userRepository;
        this.documentRepository = documentRepository;
        this.projectRepository  = projectRepository;
        this.matterRepository   = matterRepository;
        this.sessionRepository  = sessionRepository;
    }

    public User getUserById(Long id) {
        return userRepository.findById(id)
                .orElseThrow(() -> new UserNotFoundException("User not found with id: " + id));
    }

    public User getUserByEmail(String emailId) {
        return userRepository.findByEmailId(emailId)
                .orElseThrow(() -> new UserNotFoundException("User not found with email: " + emailId));
    }

    public Optional<User> getUser(String emailId) {
        return userRepository.findByEmailId(emailId);
    }

    public List<User> getAllUsersByTenant(Tenant tenant) {
        return userRepository.findAllByTenant(tenant);
    }

    public User createUser(User user) {
        if (userRepository.existsByEmailId(user.getEmailId())) {
            throw new UserAlreadyExistsException("User already exists with email: " + user.getEmailId());
        }
        return userRepository.save(user);
    }

    public User updateUser(User user) {
        getUserById(user.getId());
        return userRepository.save(user);
    }

    public void deleteUser(Long id) {
        getUserById(id);
        userRepository.deleteById(id);
    }

    @Transactional
    public void deleteAccount(User user) {
        documentRepository.deleteAll(documentRepository.findAllByOwner(user));
        projectRepository.deleteAll(projectRepository.findAllByUserOrderByCreatedAtDesc(user));
        matterRepository.deleteAll(matterRepository.findAllByUserOrderByCreatedAtDesc(user));
        sessionRepository.deleteAll(sessionRepository.findAllByUser(user));
        // UserTenantRoles cascade via CascadeType.ALL on the user's tenantRoles collection
        userRepository.delete(user);
    }

    @Override
    public UserDetails loadUserByUsername(String emailId) throws UsernameNotFoundException {
        User user = userRepository.findByEmailId(emailId)
                .orElseThrow(() -> new UsernameNotFoundException("User not found: " + emailId));

        return org.springframework.security.core.userdetails.User
                .withUsername(user.getEmailId())
                .password(user.getPassword())
                .authorities(List.of())
                .build();
    }
}
