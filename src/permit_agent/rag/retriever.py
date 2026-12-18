"""Hybrid Municipal Code RAG Retriever & Strict Citation Validator (FR-3).

Combines:
1. Okapi BM25 lexical scoring over section IDs, titles, rule metadata, and
   hierarchical Markdown code text.
2. L2-normalized word + character-ngram TF-IDF dense vector cosine similarity
   via NumPy.
3. Reciprocal Rank Fusion (RRF) + metadata filtering (by RuleCategory).
4. Session-scoped strict post-generation Citation Gate rejecting any finding
   whose `section_id` was not retrieved from the verified CodePack corpus.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np

from permit_agent.code_pack import CodePack, CorpusSection
from permit_agent.schemas import CodeCitation, ComplianceFinding, RuleCategory

TOKEN_RE = re.compile(r"[a-z0-9§.]+")


class CitationValidationError(ValueError):
    """Raised when a finding references an unverified or unretrieved code section."""


@dataclass(frozen=True)
class RetrievedSection:
    section_id: str
    title: str
    body: str
    corpus_file: str
    rrf_score: float
    bm25_score: float
    vector_score: float
    associated_rule_ids: tuple[str, ...]


def _tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def _char_ngrams(text: str, n_min: int = 3, n_max: int = 5) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text.lower()).strip()
    grams: list[str] = []
    for n in range(n_min, n_max + 1):
        if len(cleaned) >= n:
            grams.extend(cleaned[i : i + n] for i in range(len(cleaned) - n + 1))
    return grams


class HybridCodeRetriever:
    """In-memory Hybrid BM25 + Subword Vector RRF retriever over a CodePack."""

    def __init__(self, code_pack: CodePack, k1: float = 1.5, b: float = 0.75) -> None:
        self.code_pack = code_pack
        self.k1 = k1
        self.b = b

        self.section_list: list[CorpusSection] = list(code_pack.sections.values())
        self.sec_idx_by_id: dict[str, int] = {
            s.section_id: i for i, s in enumerate(self.section_list)
        }

        # Map section_id -> associated rules & categories for metadata filtering
        self.rules_by_section: dict[str, list[str]] = {s.section_id: [] for s in self.section_list}
        self.categories_by_section: dict[str, set[RuleCategory]] = {
            s.section_id: set() for s in self.section_list
        }
        rule_text_boost: dict[str, str] = {s.section_id: "" for s in self.section_list}

        for r in code_pack.rules:
            self.rules_by_section[r.section_id].append(r.rule_id)
            self.categories_by_section[r.section_id].add(r.category)
            rule_text_boost[r.section_id] += f" {r.rule_id} {r.title} {r.description} {' '.join(r.exceptions)}"

        # Build BM25 index
        self._doc_tokens: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        df: Counter[str] = Counter()

        raw_docs: list[str] = []
        for s in self.section_list:
            combined = f"{s.section_id} {s.section_id} {s.title} {s.body} {rule_text_boost[s.section_id]}"
            raw_docs.append(combined)
            toks = _tokenize(combined)
            counts = Counter(toks)
            self._doc_tokens.append(counts)
            self._doc_lens.append(len(toks))
            for term in counts:
                df[term] += 1

        n_docs = max(len(self.section_list), 1)
        self._avgdl = sum(self._doc_lens) / n_docs
        self._idf: dict[str, float] = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

        # Build Subword + Word TF-IDF L2-normalized dense matrix for cosine search
        vocab_df: Counter[str] = Counter()
        doc_feats: list[Counter[str]] = []
        for text in raw_docs:
            feats = Counter(_tokenize(text))
            for g in _char_ngrams(text, 4, 5):
                feats[f"#{g}"] += 1
            doc_feats.append(feats)
            for f_key in feats:
                vocab_df[f_key] += 1

        self._vec_vocab: dict[str, int] = {
            feat: idx for idx, (feat, _) in enumerate(vocab_df.items())
        }
        self._vec_idf = np.zeros(len(self._vec_vocab), dtype=np.float32)
        for feat, idx in self._vec_vocab.items():
            self._vec_idf[idx] = math.log(1.0 + n_docs / (1.0 + vocab_df[feat]))

        mat = np.zeros((len(self.section_list), len(self._vec_vocab)), dtype=np.float32)
        for d_i, feats in enumerate(doc_feats):
            for feat, cnt in feats.items():
                v_i = self._vec_vocab[feat]
                mat[d_i, v_i] = (1.0 + math.log(cnt)) * self._vec_idf[v_i]
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self._doc_matrix = mat / norms

    def search(
        self,
        query: str,
        top_k: int = 5,
        category: RuleCategory | None = None,
    ) -> list[RetrievedSection]:
        """Hybrid BM25 + Vector Cosine retrieval fused with Reciprocal Rank Fusion."""
        q_toks = _tokenize(query)

        # 1. BM25 lexical scores
        bm25_scores = np.zeros(len(self.section_list), dtype=np.float32)
        for i, counts in enumerate(self._doc_tokens):
            dl = self._doc_lens[i]
            score = 0.0
            for qt in q_toks:
                if qt not in counts:
                    continue
                tf = counts[qt]
                idf = self._idf.get(qt, 0.0)
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(self._avgdl, 1.0)))
                score += idf * (tf * (self.k1 + 1.0)) / max(denom, 1e-9)
            bm25_scores[i] = score

        # 2. Subword + Word Vector Cosine scores
        q_vec = np.zeros(len(self._vec_vocab), dtype=np.float32)
        q_feats = Counter(q_toks)
        for g in _char_ngrams(query, 4, 5):
            q_feats[f"#{g}"] += 1
        for feat, cnt in q_feats.items():
            v_i = self._vec_vocab.get(feat)
            if v_i is not None:
                q_vec[v_i] = (1.0 + math.log(cnt)) * self._vec_idf[v_i]
        q_norm = float(np.linalg.norm(q_vec))
        if q_norm > 0:
            q_vec /= q_norm
        vec_scores = self._doc_matrix @ q_vec

        # Candidate indices after optional category metadata filter
        candidates = [
            i
            for i, s in enumerate(self.section_list)
            if category is None or category in self.categories_by_section[s.section_id]
        ]
        if not candidates:
            return []

        bm25_order = sorted(candidates, key=lambda idx: float(bm25_scores[idx]), reverse=True)
        vec_order = sorted(candidates, key=lambda idx: float(vec_scores[idx]), reverse=True)

        bm25_rank = {idx: r for r, idx in enumerate(bm25_order, start=1)}
        vec_rank = {idx: r for r, idx in enumerate(vec_order, start=1)}

        rrf_k = 60.0
        fused: list[RetrievedSection] = []
        for idx in candidates:
            s = self.section_list[idx]
            rrf = (1.0 / (rrf_k + bm25_rank[idx])) + (1.0 / (rrf_k + vec_rank[idx]))
            fused.append(
                RetrievedSection(
                    section_id=s.section_id,
                    title=s.title,
                    body=s.body,
                    corpus_file=s.corpus_file,
                    rrf_score=round(rrf, 6),
                    bm25_score=round(float(bm25_scores[idx]), 4),
                    vector_score=round(float(vec_scores[idx]), 4),
                    associated_rule_ids=tuple(self.rules_by_section[s.section_id]),
                )
            )

        fused.sort(key=lambda item: (item.rrf_score, item.bm25_score), reverse=True)
        return fused[:top_k]

    def retrieve_for_rule(self, rule_id: str) -> tuple[RetrievedSection, CodeCitation]:
        """Retrieve the authoritative section & grounded CodeCitation for a planned rule."""
        rule = self.code_pack.rules_by_id.get(rule_id)
        if rule is None:
            raise KeyError(f"Unknown rule_id '{rule_id}' in CodePack '{self.code_pack.manifest.pack_id}'")
        hits = self.search(
            query=f"{rule.section_id} {rule.title} {rule.description}",
            top_k=3,
            category=rule.category,
        )
        matched = next((h for h in hits if h.section_id == rule.section_id), None)
        if matched is None:
            sec = self.code_pack.sections[rule.section_id]
            matched = RetrievedSection(
                section_id=sec.section_id,
                title=sec.title,
                body=sec.body,
                corpus_file=sec.corpus_file,
                rrf_score=1.0,
                bm25_score=1.0,
                vector_score=1.0,
                associated_rule_ids=tuple(self.rules_by_section[sec.section_id]),
            )
        citation = CodeCitation(
            section_id=matched.section_id,
            title=matched.title,
            excerpt=rule.excerpt,
            corpus_file=matched.corpus_file,
        )
        return matched, citation

    def validate_finding_citations(
        self,
        findings: list[ComplianceFinding],
        session_retrieved_section_ids: set[str] | None = None,
    ) -> None:
        """Strict post-generation citation validator (FR-3).

        Raises CitationValidationError if any finding cites a section_id not in
        the verified CodePack corpus or not retrieved in the active review session.
        """
        for f in findings:
            sec_id = f.citation.section_id.strip()
            if not self.code_pack.is_valid_citation(sec_id):
                raise CitationValidationError(
                    f"Finding '{f.finding_id}' ({f.rule_id}) cites unverified section '{sec_id}' "
                    f"not present in CodePack '{self.code_pack.manifest.pack_id}'."
                )
            if session_retrieved_section_ids is not None and sec_id not in session_retrieved_section_ids:
                raise CitationValidationError(
                    f"Finding '{f.finding_id}' ({f.rule_id}) cites '{sec_id}' which was NOT "
                    "retrieved in the current RAG session."
                )
            expected_rule = self.code_pack.rules_by_id.get(f.rule_id)
            if expected_rule and sec_id != expected_rule.section_id:
                raise CitationValidationError(
                    f"Finding '{f.finding_id}' ({f.rule_id}) cites '{sec_id}' instead of "
                    f"authoritative rule section '{expected_rule.section_id}'."
                )
