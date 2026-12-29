from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import requests

try:
    from rank_bm25 import BM25Okapi as _RankBM25Okapi  # type: ignore

    HAS_RANK_BM25 = True
except ImportError:
    _RankBM25Okapi = None
    HAS_RANK_BM25 = False


class _PurePythonBM25Okapi:
    """Pure-Python Okapi BM25 fallback used when `rank_bm25` is not installed."""

    def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.corpus = corpus
        self.k1 = k1
        self.b = b
        self.corpus_size = len(corpus)
        self.doc_lens = [len(doc) for doc in corpus]
        self.avgdl = (sum(self.doc_lens) / self.corpus_size) if self.corpus_size else 1.0
        self.doc_freqs = [Counter(doc) for doc in corpus]
        df: Counter[str] = Counter()
        for freq in self.doc_freqs:
            for term in freq:
                df[term] += 1
        self.idf = {
            term: math.log(((self.corpus_size - count + 0.5) / (count + 0.5)) + 1.0)
            for term, count in df.items()
        }

    def get_scores(self, query: list[str]) -> np.ndarray:
        scores = np.zeros(self.corpus_size, dtype=np.float32)
        if self.corpus_size == 0 or not query:
            return scores
        for i, tf in enumerate(self.doc_freqs):
            dl = self.doc_lens[i] or 1
            denom_norm = self.k1 * (1.0 - self.b + self.b * (dl / max(self.avgdl, 1e-6)))
            s = 0.0
            for term in query:
                freq = tf.get(term, 0)
                if freq == 0:
                    continue
                idf = self.idf.get(term, 0.0)
                s += idf * ((freq * (self.k1 + 1.0)) / max(freq + denom_norm, 1e-6))
            scores[i] = s
        return scores


def _build_bm25(tokenized_corpus: list[list[str]]):
    if _RankBM25Okapi is not None:
        return _RankBM25Okapi(tokenized_corpus)
    return _PurePythonBM25Okapi(tokenized_corpus)

from core.models import AmendmentItem, TenderClause

try:
    import faiss  # type: ignore

    HAS_FAISS = True
except Exception:
    HAS_FAISS = False


_EMBEDDER = None
_EMBEDDER_LOCK = threading.Lock()
_EMBEDDER_FAILED_COUNT = 0
_MAX_EMBEDDER_RETRIES = 2

_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
        "in", "is", "it", "its", "of", "on", "or", "shall", "should", "that", "the",
        "this", "to", "was", "were", "will", "with", "must", "may", "all", "any",
        "hereby", "now", "also", "such", "under", "per", "clause", "section", "para",
    }
)

# Domain synonym expansion for Indian public procurement / energy tenders
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "emd": ("earnest", "money", "deposit"),
    "pbg": ("performance", "bank", "guarantee"),
    "bg": ("bank", "guarantee"),
    "ld": ("liquidated", "damages"),
    "rte": ("round", "trip", "efficiency"),
    "gfm": ("grid", "forming"),
    "fy": ("financial", "year"),
    "boq": ("bill", "quantities"),
    "nit": ("notice", "inviting", "tender"),
    "rfp": ("request", "proposal"),
    "rfs": ("request", "selection"),
    "loa": ("letter", "award"),
}

_HASH_DIM = 2048


class _GeminiEmbedder:
    """Lightweight cloud dense embedder using Gemini batchEmbedContents REST API."""

    def __init__(self, api_key: str, model: Optional[str] = None) -> None:
        self._api_key = api_key
        self._model = (
            model
            or os.environ.get("GEMINI_EMBEDDING_MODEL", "").strip()
            or "gemini-embedding-001"
        )
        self.engine_name = f"gemini:{self._model}"

    def encode(self, texts: list[str], normalize_embeddings: bool = True) -> np.ndarray:
        if not texts:
            return np.zeros((0, 1), dtype=np.float32)

        model_path = self._model if self._model.startswith("models/") else f"models/{self._model}"
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:batchEmbedContents?key={self._api_key}"
        vectors: list[list[float]] = []

        for start in range(0, len(texts), 50):
            batch = texts[start : start + 50]
            body = {
                "requests": [
                    {
                        "model": model_path,
                        "content": {"parts": [{"text": (t or " ")[:6000]}]},
                    }
                    for t in batch
                ]
            }
            resp = requests.post(url, json=body, timeout=20)
            if resp.status_code != 200:
                raise RuntimeError(f"Gemini embeddings HTTP {resp.status_code}")
            embs = resp.json().get("embeddings", [])
            if len(embs) != len(batch):
                raise RuntimeError("Gemini embeddings count mismatch")
            for item in embs:
                vectors.append([float(x) for x in item.get("values", [])])

        mat = np.asarray(vectors, dtype=np.float32)
        if normalize_embeddings and mat.shape[0] > 0:
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms = np.where(norms > 0, norms, 1.0)
            mat = mat / norms
        return mat


def get_embedder():
    """Thread-safe lazy loader for local sentence-transformers or Gemini API dense embeddings."""
    global _EMBEDDER, _EMBEDDER_FAILED_COUNT
    if _EMBEDDER is not None:
        return _EMBEDDER
    if _EMBEDDER_FAILED_COUNT >= _MAX_EMBEDDER_RETRIES:
        return None
    with _EMBEDDER_LOCK:
        if _EMBEDDER is not None:
            return _EMBEDDER
        if _EMBEDDER_FAILED_COUNT >= _MAX_EMBEDDER_RETRIES:
            return None
        try:
            from sentence_transformers import SentenceTransformer

            _EMBEDDER = SentenceTransformer("all-MiniLM-L6-v2")
            return _EMBEDDER
        except Exception:
            pass

        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if gemini_key:
            _EMBEDDER = _GeminiEmbedder(gemini_key)
            return _EMBEDDER

        _EMBEDDER_FAILED_COUNT += 1
        _EMBEDDER = None
        return _EMBEDDER


def _tokenize(text: str, expand_synonyms: bool = True) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    out: list[str] = []
    for tok in raw_tokens:
        if len(tok) <= 1 or tok in _STOP_WORDS:
            continue
        out.append(tok)
        if expand_synonyms and tok in _SYNONYMS:
            out.extend(_SYNONYMS[tok])
    return out


def _normalize_ref(ref: str) -> str:
    return re.sub(r"\s+", " ", (ref or "").lower().strip())


def _extract_core_identifier(label: str) -> str:
    """Extract e.g. '4.2(b)' from 'Clause 4.2(b)' or 'iii' from 'Section III - Eligibility'."""
    s = (label or "").lower().strip()
    s = re.sub(
        r"^(?:sub-?clause|clause|section|para(?:graph)?|article|schedule|annexure)\s+",
        "",
        s,
    )
    s = re.split(r"\s+[-–—:]\s+", s, maxsplit=1)[0].strip()
    return s


def _extract_all_refs(item: AmendmentItem) -> list[str]:
    refs: list[str] = []
    seen_norm: set[str] = set()

    def add(val: str) -> None:
        cleaned = re.sub(r"\s+", " ", val.strip())
        norm = _normalize_ref(cleaned)
        if cleaned and norm not in seen_norm:
            seen_norm.add(norm)
            refs.append(cleaned)

    if item.referenced_clause_hint:
        add(item.referenced_clause_hint)

    explicit_pat = re.compile(
        r"\b(?:Sub-?[Cc]lause|Clause|Section|Para(?:graph)?|Article|Schedule|Annexure)"
        r"\s+(?:[IVXLCDM]+|\d+(?:[.\-]\d+)*)(?:\([a-zA-Z0-9]+\))*",
        re.IGNORECASE,
    )
    for m in explicit_pat.finditer(item.raw_text):
        add(m.group(0))

    # Avoid adding secondary cross-references when an explicit primary hint exists
    if not refs:
        bare_pat = re.compile(r"\b\d+(?:\.\d+)+(?:\([a-zA-Z0-9]+\))*\b")
        for m in bare_pat.finditer(item.raw_text):
            add(f"Clause {m.group(0)}")
    return refs


def _hashed_ngram_vectors(texts: list[str], dim: int = _HASH_DIM) -> np.ndarray:
    """
    Memory-bounded deterministic fallback embeddings using feature hashing over word + char n-grams.
    Replaces unbounded (N x vocab_size) dense matrices.
    """
    mat = np.zeros((len(texts), dim), dtype=np.float32)
    for row_idx, t in enumerate(texts):
        tokens = _tokenize(t, expand_synonyms=True)
        features = list(tokens)
        # Word bigrams
        for i in range(max(0, len(tokens) - 1)):
            features.append(f"{tokens[i]}_{tokens[i + 1]}")
        # Character trigrams for morphology / slight renames
        for w in tokens:
            if len(w) >= 4:
                for i in range(len(w) - 2):
                    features.append(f"c:{w[i:i + 3]}")
        for feat in features:
            h = int.from_bytes(hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest(), "little")
            idx = h % dim
            sign = 1.0 if ((h >> 31) & 1) == 0 else -1.0
            mat[row_idx, idx] += sign
        norm = float(np.linalg.norm(mat[row_idx]))
        if norm > 0:
            mat[row_idx] /= norm
    return mat


def _detect_subject_domain(text: str) -> Optional[str]:
    """Identify distinct obligation domains to avoid false cross-matching."""
    low = (text or "").lower()
    if "bank guarantee" in low and ("validity" in low or "valid for" in low or "remain valid" in low):
        if "earnest money" in low or re.search(r"\bemd\b", low):
            return "emd_guarantee"
        return "bank_guarantee_validity"
    if "bid validity" in low or "bids shall remain valid" in low or "validity of bids" in low:
        return "bid_validity"
    if "earnest money" in low or re.search(r"\bemd\b", low):
        return "emd"
    if "performance bank guarantee" in low or re.search(r"\bpbg\b", low) or "performance security" in low:
        return "pbg"
    if "turnover" in low or "net worth" in low:
        return "financial_eligibility"
    if "submission deadline" in low or "last date and time for" in low or "uploaded on or before" in low:
        return "submission_deadline"
    if "grid-forming" in low or "grid forming" in low or re.search(r"\bgfm\b", low) or "round trip efficiency" in low or re.search(r"\brte\b", low):
        return "technical_bess"
    if "annexure" in low:
        return "annexure"
    return None


def _is_subject_conflict(amd_domain: Optional[str], clause_domain: Optional[str]) -> bool:
    """Block clearly incompatible obligation cross-matches."""
    if not amd_domain or not clause_domain:
        return False
    incompatible = {
        frozenset({"bid_validity", "bank_guarantee_validity"}),
        frozenset({"bid_validity", "emd_guarantee"}),
        frozenset({"bid_validity", "emd"}),
        frozenset({"bid_validity", "pbg"}),
    }
    return frozenset({amd_domain, clause_domain}) in incompatible


def _title_similarity(query_text: str, clause: TenderClause) -> float:
    q_tokens = set(_tokenize(query_text, expand_synonyms=True))
    t_tokens = set(_tokenize(f"{clause.title} {clause.section_heading}", expand_synonyms=True))
    if not q_tokens or not t_tokens:
        return 0.0
    overlap = len(q_tokens & t_tokens)
    return overlap / max(min(len(t_tokens), 6), 1)


@dataclass
class MatchCandidate:
    clause: TenderClause
    score: float
    bm25_score: float
    dense_score: float
    stage: str
    rrf_score: float = 0.0
    title_score: float = 0.0
    subject_compatible: bool = True


@dataclass
class MatchResult:
    best_clause: Optional[TenderClause]
    candidates: list[MatchCandidate]
    match_method: str  # "stage1_exact" | "stage2_hybrid" | "stage2_moved_renamed" | "none"
    confidence: float
    is_tie: bool
    moved_or_renamed: bool = False
    signals: dict[str, float | bool | str] = field(default_factory=dict)


class HybridClauseMatcher:
    """
    Advanced multi-signal clause matcher:
      - Stage 1: Exact / prefix reference match with subject compatibility guard.
      - Stage 2: Hybrid retrieval combining saturated BM25, dense embeddings (FAISS/numpy),
                 Reciprocal Rank Fusion (RRF), title similarity, and moved/renamed detection.
    """

    def __init__(self, clauses: list[TenderClause], use_dense_model: bool = True) -> None:
        self.clauses = clauses
        self.clause_texts = [
            f"{c.clause_id} {c.title} {c.section_heading}\n{c.text}".strip() for c in clauses
        ]
        self.tokenized_corpus = [_tokenize(t, expand_synonyms=True) for t in self.clause_texts]
        self.bm25 = _build_bm25(self.tokenized_corpus) if clauses else None
        self.bm25_engine = "rank_bm25" if HAS_RANK_BM25 else "pure_python_bm25"
        self.clause_domains = [
            _detect_subject_domain(f"{c.title} {c.section_heading} {c.text}") for c in clauses
        ]

        self.embedder = get_embedder() if use_dense_model else None
        self.faiss_index = None
        self.embeddings = np.zeros((0, 1), dtype=np.float32)

        if clauses:
            if self.embedder is not None:
                try:
                    embs = self.embedder.encode(self.clause_texts, normalize_embeddings=True)
                    self.embeddings = np.asarray(embs, dtype=np.float32)
                except Exception:
                    self.embedder = None
                    self.embeddings = _hashed_ngram_vectors(self.clause_texts)
            else:
                self.embeddings = _hashed_ngram_vectors(self.clause_texts)

            if HAS_FAISS and self.embeddings.shape[0] > 0:
                dim = self.embeddings.shape[1]
                self.faiss_index = faiss.IndexFlatIP(dim)
                self.faiss_index.add(self.embeddings)

    def _dense_scores(self, query: str) -> np.ndarray:
        if not self.clauses:
            return np.zeros(0, dtype=np.float32)
        if self.embedder is not None:
            try:
                q_emb = self.embedder.encode([query], normalize_embeddings=True)
                q_vec = np.asarray(q_emb, dtype=np.float32)
            except Exception:
                q_vec = _hashed_ngram_vectors([query])
        else:
            q_vec = _hashed_ngram_vectors([query])

        if self.faiss_index is not None:
            scores, idxs = self.faiss_index.search(q_vec, len(self.clauses))
            out = np.zeros(len(self.clauses), dtype=np.float32)
            for s, idx in zip(scores[0], idxs[0]):
                if idx >= 0:
                    out[idx] = float(s)
            return out

        return (self.embeddings @ q_vec[0]).astype(np.float32)

    def _hybrid_rank(
        self,
        query: str,
        subset_indices: Optional[list[int]] = None,
        amd_domain: Optional[str] = None,
    ) -> list[MatchCandidate]:
        if not self.clauses or self.bm25 is None:
            return []

        q_tokens = _tokenize(query, expand_synonyms=True)
        bm25_raw = np.asarray(self.bm25.get_scores(q_tokens), dtype=np.float32)
        dense_raw = self._dense_scores(query)

        # Saturated BM25 scaling avoids inflating tiny noise to 1.0
        bm25_pos = np.maximum(bm25_raw, 0.0)
        bm25_norm = bm25_pos / (bm25_pos + 3.0)
        dense_norm = np.clip(dense_raw, 0.0, 1.0)

        indices = subset_indices if subset_indices is not None else list(range(len(self.clauses)))

        # Compute RRF ranks within candidate pool
        bm25_order = sorted(indices, key=lambda i: float(bm25_pos[i]), reverse=True)
        dense_order = sorted(indices, key=lambda i: float(dense_norm[i]), reverse=True)
        rrf_k = 10.0
        bm25_ranks = {idx: rank + 1 for rank, idx in enumerate(bm25_order)}
        dense_ranks = {idx: rank + 1 for rank, idx in enumerate(dense_order)}
        max_rrf = 2.0 / (rrf_k + 1.0)

        w_dense = 0.45 if self.embedder is not None else 0.35
        w_bm25 = 0.35 if self.embedder is not None else 0.40
        w_rrf = 0.12
        w_title = 0.08 if self.embedder is not None else 0.13

        candidates: list[MatchCandidate] = []
        for i in indices:
            clause = self.clauses[i]
            rrf_raw = (1.0 / (rrf_k + bm25_ranks[i])) + (1.0 / (rrf_k + dense_ranks[i]))
            rrf_norm = rrf_raw / max_rrf if max_rrf > 0 else 0.0
            t_sim = min(1.0, _title_similarity(query, clause))
            conflict = _is_subject_conflict(amd_domain, self.clause_domains[i])

            score = (
                w_bm25 * float(bm25_norm[i])
                + w_dense * float(dense_norm[i])
                + w_rrf * rrf_norm
                + w_title * t_sim
            )
            if conflict:
                score *= 0.25  # strongly penalize incompatible domains (e.g. bid validity vs BG)
            elif amd_domain and amd_domain == self.clause_domains[i]:
                score = min(1.0, score + 0.12)

            candidates.append(
                MatchCandidate(
                    clause=clause,
                    score=float(score),
                    bm25_score=float(bm25_norm[i]),
                    dense_score=float(dense_norm[i]),
                    stage="stage2_hybrid",
                    rrf_score=round(rrf_norm, 4),
                    title_score=round(t_sim, 4),
                    subject_compatible=not conflict,
                )
            )

        candidates.sort(key=lambda c: c.score, reverse=True)
        return candidates

    def match(self, amendment: AmendmentItem, top_k: int = 3) -> MatchResult:
        if not self.clauses:
            return MatchResult(
                best_clause=None,
                candidates=[],
                match_method="none",
                confidence=0.0,
                is_tie=False,
                moved_or_renamed=False,
            )

        amd_domain = _detect_subject_domain(amendment.raw_text)
        refs = _extract_all_refs(amendment)
        primary_ref_core = _extract_core_identifier(refs[0]) if refs else ""

        # ── Stage 1: Exact / Regex Reference Match (with subject guardrail) ────
        exact_indices: list[int] = []
        prefix_indices: list[int] = []
        rejected_conflict_refs: list[str] = []

        for ref in refs:
            ref_norm = _normalize_ref(ref)
            ref_core = _extract_core_identifier(ref)
            for idx, clause in enumerate(self.clauses):
                cid_norm = _normalize_ref(clause.clause_id)
                cid_core = _extract_core_identifier(clause.clause_id)
                matched = cid_norm == ref_norm or (ref_core and cid_core == ref_core)
                prefix_matched = bool(
                    ref_core
                    and cid_core.startswith(ref_core)
                    and (len(cid_core) == len(ref_core) or cid_core[len(ref_core)] in ".(")
                )
                if matched or prefix_matched:
                    if _is_subject_conflict(amd_domain, self.clause_domains[idx]):
                        rejected_conflict_refs.append(clause.clause_id)
                        continue
                    if matched and idx not in exact_indices:
                        exact_indices.append(idx)
                    elif prefix_matched and idx not in prefix_indices:
                        prefix_indices.append(idx)

        if len(exact_indices) == 1:
            c = self.clauses[exact_indices[0]]
            cand = MatchCandidate(
                clause=c,
                score=0.98,
                bm25_score=1.0,
                dense_score=1.0,
                stage="stage1_exact",
                rrf_score=1.0,
                title_score=round(min(1.0, _title_similarity(amendment.raw_text, c)), 4),
                subject_compatible=True,
            )
            return MatchResult(
                best_clause=c,
                candidates=[cand],
                match_method="stage1_exact",
                confidence=0.96,
                is_tie=False,
                moved_or_renamed=False,
                signals={"stage": "exact_ref", "domain": amd_domain or "unknown"},
            )

        stage1_pool = exact_indices or prefix_indices
        if stage1_pool:
            if len(stage1_pool) == 1:
                c = self.clauses[stage1_pool[0]]
                cand = MatchCandidate(
                    clause=c,
                    score=0.94,
                    bm25_score=1.0,
                    dense_score=1.0,
                    stage="stage1_exact",
                    rrf_score=1.0,
                    title_score=round(min(1.0, _title_similarity(amendment.raw_text, c)), 4),
                    subject_compatible=True,
                )
                return MatchResult(
                    best_clause=c,
                    candidates=[cand],
                    match_method="stage1_exact",
                    confidence=0.92,
                    is_tie=False,
                    moved_or_renamed=False,
                    signals={"stage": "prefix_ref", "domain": amd_domain or "unknown"},
                )

            ranked = self._hybrid_rank(amendment.raw_text, subset_indices=stage1_pool, amd_domain=amd_domain)
            top = ranked[:top_k]
            is_tie = len(top) >= 2 and (top[0].score - top[1].score) < 0.05
            conf = 0.68 if is_tie else 0.88
            return MatchResult(
                best_clause=top[0].clause,
                candidates=top,
                match_method="stage1_exact",
                confidence=conf,
                is_tie=is_tie,
                moved_or_renamed=False,
                signals={"stage": "stage1_disambiguated", "domain": amd_domain or "unknown"},
            )

        # ── Stage 2: Hybrid Retrieval (BM25 + Dense/FAISS + RRF + Title) ───────
        ranked = self._hybrid_rank(amendment.raw_text, amd_domain=amd_domain)
        top = ranked[:top_k]
        min_threshold = 0.28 if self.embedder is not None else 0.24

        if not top or top[0].score < min_threshold or not top[0].subject_compatible:
            return MatchResult(
                best_clause=None,
                candidates=top,
                match_method="none",
                confidence=0.0,
                is_tie=False,
                moved_or_renamed=False,
                signals={
                    "stage": "unmatched",
                    "top_score": round(top[0].score, 4) if top else 0.0,
                    "rejected_conflicts": len(rejected_conflict_refs),
                },
            )

        is_tie = (
            len(top) >= 2
            and (top[0].score - top[1].score) < 0.045
            and top[1].score >= min_threshold
            and top[1].subject_compatible
        )

        # Detect moved / renamed / restructured clause:
        # Amendment cited a clause number (or different title) that does not match the best clause ID
        best_core = _extract_core_identifier(top[0].clause.clause_id)
        moved_or_renamed = bool(
            (primary_ref_core and primary_ref_core != best_core)
            or (rejected_conflict_refs and top[0].score >= min_threshold)
        )
        method = "stage2_moved_renamed" if moved_or_renamed else "stage2_hybrid"

        # Conservative retrieval confidence calibrated to [0.40, 0.90]
        raw_conf = 0.25 + 0.70 * top[0].score
        if moved_or_renamed:
            raw_conf = min(raw_conf, 0.80)
        if is_tie:
            raw_conf = min(raw_conf, 0.65)
        conf = round(min(0.90, max(0.40, raw_conf)), 3)

        return MatchResult(
            best_clause=top[0].clause,
            candidates=top,
            match_method=method,
            confidence=conf,
            is_tie=is_tie,
            moved_or_renamed=moved_or_renamed,
            signals={
                "stage": method,
                "bm25": round(top[0].bm25_score, 4),
                "dense": round(top[0].dense_score, 4),
                "rrf": round(top[0].rrf_score, 4),
                "title": round(top[0].title_score, 4),
                "domain": amd_domain or "unknown",
                "rejected_conflicts": len(rejected_conflict_refs),
            },
        )
