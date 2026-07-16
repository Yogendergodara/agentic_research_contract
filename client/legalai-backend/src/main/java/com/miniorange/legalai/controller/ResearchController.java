package com.miniorange.legalai.controller;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/research")
public class ResearchController {

    @GetMapping("/search")
    public ResponseEntity<Map<String, Object>> search(
            @RequestParam String q,
            @RequestParam(required = false) String jurisdiction,
            @RequestParam(defaultValue = "10") int limit) {

        List<Map<String, Object>> results = List.of(
                Map.of(
                        "title", "Understanding Force Majeure Clauses Post-COVID",
                        "excerpt", "Courts have increasingly scrutinized force majeure provisions following the pandemic. "
                                + "The key question is whether the triggering event was foreseeable at contract formation.",
                        "source", "Harvard Law Review",
                        "url", "https://harvardlawreview.org",
                        "relevanceScore", 0.94
                ),
                Map.of(
                        "title", "Limitation of Liability Clauses: Enforceability Standards",
                        "excerpt", "A limitation of liability clause will generally be enforced unless it contravenes public policy "
                                + "or the party seeking enforcement engaged in gross negligence or willful misconduct.",
                        "source", "Restatement (Second) of Contracts § 195",
                        "url", "https://ali.org",
                        "relevanceScore", 0.89
                ),
                Map.of(
                        "title", "Indemnification in Commercial Contracts",
                        "excerpt", "Broadly worded indemnification clauses that purport to cover a party's own negligence "
                                + "are enforceable in most jurisdictions when the intent is expressed in clear and unequivocal terms.",
                        "source", "UCC Article 2 Commentary",
                        "url", "https://law.cornell.edu/ucc",
                        "relevanceScore", 0.83
                )
        );

        List<Map<String, Object>> citations = List.of(
                Map.of("label", "Restatement (Second) of Contracts § 195", "source", "ALI", "url", "https://ali.org"),
                Map.of("label", "UCC § 2-302 Unconscionable Contract", "source", "Cornell LII", "url", "https://law.cornell.edu/ucc/2/2-302")
        );

        return ResponseEntity.ok(Map.of("results", results.subList(0, Math.min(limit, results.size())), "citations", citations));
    }
}
