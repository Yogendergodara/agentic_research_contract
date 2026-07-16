package com.miniorange.legalai;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.data.jpa.repository.config.EnableJpaAuditing;

@SpringBootApplication
@EnableJpaAuditing
public class LegalaiApplication {

	public static void main(String[] args) {
		SpringApplication.run(LegalaiApplication.class, args);
	}

}
