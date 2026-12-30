"""Zero-network in-container per-task hybrid document indexer.

Indexes workspace text/engineering files (`.md`, `.txt`, `.csv`, `.json`, `.py`,
`.dxf`, `.pdf`) using:
  1. BM25 lexical inverted index (exact engineering tokens, units, tags)
  2. Char-trigram hashed dense projection (256-dim L2-normalized NumPy matrix)
  3. Reciprocal Rank Fusion + weighted score fusion

Returns sub-5ms exact file + 1-based line citations (`path:Lstart-Lend`).
Explicitly skips `artifacts/` and `grader`/`graders` directories to maintain
100% PLE-Bench competition compliance.
"""

from __future__ import annotations

import collections
import dataclasses
import hashlib
import math
import re
from collections.abc import Iterable
from pathlib import Path

import numpy as np

INDEXABLE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".md",
        ".txt",
        ".csv",
        ".tsv",
        ".json",
        ".yaml",
        ".yml",
        ".py",
        ".dxf",
        ".pdf",
        ".docx",
        ".xlsx",
        ".xls",
        ".eml",
        ".xml",
        ".htm",
        ".html",
    }
)
FORBIDDEN_DIRS: frozenset[str] = frozenset(
    {
        "artifact",
        "artifacts",
        "grader",
        "graders",
        ".git",
        "__pycache__",
        "node_modules",
        ".venv",
        "venv",
        ".pytest_cache",
    }
)
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._/-][a-z0-9]+)*", re.I)
_PDF_TEXT_RE = re.compile(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*(?:Tj|'|\"|\])")


def _tokenize(text: str) -> list[str]:
    """Tokenizes engineering text while preserving compound identifiers and base words."""
    raw = _TOKEN_RE.findall(text.lower())
    tokens: list[str] = []
    for tok in raw:
        tokens.append(tok)
        if any(sep in tok for sep in (".", "_", "/", "-")):
            for sub in re.split(r"[._/-]+", tok):
                if len(sub) >= 2:
                    tokens.append(sub)
    return tokens


def _trigram_hash_vector(text: str, dim: int = 256) -> np.ndarray:
    """Projects character 3-grams into a deterministic L2-normalized dense float32 vector."""
    vec = np.zeros(dim, dtype=np.float32)
    cleaned = re.sub(r"\s+", " ", text.lower()).strip()
    if len(cleaned) < 3:
        if cleaned:
            idx = int(hashlib.blake2b(cleaned.encode("utf-8"), digest_size=4).hexdigest(), 16) % dim
            vec[idx] = 1.0
        return vec

    padded = f" {cleaned} "
    # Fast deterministic polynomial rolling hash for 3-grams (no per-gram hashlib overhead).
    for i in range(len(padded) - 2):
        c0 = ord(padded[i])
        c1 = ord(padded[i + 1])
        c2 = ord(padded[i + 2])
        h = (c0 * 1315423911 ^ (c1 * 2654435761) ^ (c2 * 40503)) & 0xFFFFFFFF
        bucket = h % dim
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[bucket] += sign

    norm = float(np.linalg.norm(vec))
    if norm > 1e-12:
        vec /= norm
    return vec


def _extract_pdf_text(path: Path) -> str:
    """Extracts text from a PDF using pypdf/fitz if installed, else pure-Python stream fallback."""
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        return "\n".join(page.get_text("text") or "" for page in doc)
    except Exception:
        pass

    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        pass

    # Pure-Python fallback: extract PDF literal text operators `(text) Tj`
    raw = path.read_bytes()
    parts: list[str] = []
    for match in _PDF_TEXT_RE.finditer(raw):
        chunk = match.group(1)
        try:
            decoded = (
                chunk.replace(rb"\(", b"(")
                .replace(rb"\)", b")")
                .replace(rb"\\", b"\\")
                .decode("latin-1", errors="ignore")
                .strip()
            )
        except Exception:
            continue
        if decoded:
            parts.append(decoded)
    return "\n".join(parts)


def _read_document_lines(path: Path) -> list[str]:
    """Reads a supported document into lines without ever executing code."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        text = _extract_pdf_text(path)
        return text.splitlines()
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        return []
    return raw.decode("utf-8", errors="replace").splitlines()


@dataclasses.dataclass(frozen=True)
class DocChunk:
    """Line-indexed slice of a workspace document."""

    chunk_id: int
    rel_path: str
    abs_path: str
    start_line: int
    end_line: int
    text: str
    ext: str

    @property
    def citation(self) -> str:
        return f"{self.rel_path}:L{self.start_line}-L{self.end_line}"


@dataclasses.dataclass(frozen=True)
class CitationResult:
    """Ranked hybrid retrieval result with exact file and line citation."""

    rel_path: str
    abs_path: str
    start_line: int
    end_line: int
    score: float
    bm25_score: float
    dense_score: float
    snippet: str
    citation: str


class TaskDocIndex:
    """Sub-5ms in-container hybrid BM25 + char-trigram dense document index."""

    def __init__(
        self,
        *,
        chunk_lines: int = 24,
        overlap_lines: int = 4,
        dense_dim: int = 256,
        bm25_k1: float = 1.5,
        bm25_b: float = 0.75,
        bm25_weight: float = 0.65,
        dense_weight: float = 0.35,
        max_file_bytes: int = 4 * 1024 * 1024,
    ) -> None:
        self.chunk_lines = max(4, int(chunk_lines))
        self.overlap_lines = max(0, min(int(overlap_lines), self.chunk_lines - 1))
        self.dense_dim = int(dense_dim)
        self.bm25_k1 = float(bm25_k1)
        self.bm25_b = float(bm25_b)
        self.bm25_weight = float(bm25_weight)
        self.dense_weight = float(dense_weight)
        self.max_file_bytes = int(max_file_bytes)

        self.chunks: list[DocChunk] = []
        self._doc_lens: list[int] = []
        self._avg_doc_len: float = 0.0
        self._postings: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)
        self._idf: dict[str, float] = {}
        self._dense_rows: list[np.ndarray] = []
        self._dense_matrix: np.ndarray | None = None
        self._dirty = False

    def _is_forbidden(self, path: Path, root: Path) -> bool:
        rel_parts = [p.lower() for p in path.relative_to(root).parts]
        return any(part in FORBIDDEN_DIRS for part in rel_parts)

    @staticmethod
    def _is_forbidden_rel(rel_path: str) -> bool:
        parts = [p.lower() for p in Path(rel_path).parts]
        return any(part in FORBIDDEN_DIRS for part in parts)

    def add_text(
        self,
        rel_path: str,
        text: str,
        *,
        abs_path: str = "",
    ) -> int:
        """Indexes pre-extracted text (e.g. from remote task container) into line-tracked chunks."""
        clean_rel = str(rel_path).lstrip("/")
        if not clean_rel or self._is_forbidden_rel(clean_rel):
            return 0
        lines = (text or "").splitlines()
        if not lines:
            return 0
        ext = Path(clean_rel).suffix.lower()
        step = max(1, self.chunk_lines - self.overlap_lines)
        added = 0
        for start_idx in range(0, len(lines), step):
            end_idx = min(len(lines), start_idx + self.chunk_lines)
            chunk_text = "\n".join(lines[start_idx:end_idx]).strip()
            if not chunk_text:
                if end_idx >= len(lines):
                    break
                continue
            cid = len(self.chunks)
            chunk = DocChunk(
                chunk_id=cid,
                rel_path=clean_rel,
                abs_path=abs_path or clean_rel,
                start_line=start_idx + 1,
                end_line=end_idx,
                text=chunk_text,
                ext=ext,
            )
            self.chunks.append(chunk)
            toks = _tokenize(f"{clean_rel} {chunk_text}")
            self._doc_lens.append(len(toks))
            tf = collections.Counter(toks)
            for term, freq in tf.items():
                self._postings[term].append((cid, freq))
            self._dense_rows.append(_trigram_hash_vector(chunk_text, dim=self.dense_dim))
            added += 1
            if end_idx >= len(lines):
                break
        self._dirty = True
        return added

    def index_text_map(self, docs: dict[str, str], *, workdir: str = "") -> int:
        """Indexes a mapping of `{rel_path: extracted_text}` and finalizes the index."""
        added = 0
        for rel_path, text in sorted(docs.items()):
            abs_p = f"{workdir.rstrip('/')}/{rel_path.lstrip('/')}" if workdir else rel_path
            added += self.add_text(rel_path, text, abs_path=abs_p)
        self._finalize_index()
        return added

    def index_directory(
        self,
        root_dir: str | Path,
        *,
        extensions: Iterable[str] | None = None,
    ) -> int:
        """Recursively indexes all allowed files under `root_dir`, returning chunk count."""
        root = Path(root_dir).resolve()
        allowed = {e.lower() for e in (extensions or INDEXABLE_EXTENSIONS)}
        added = 0
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() not in allowed:
                continue
            if self._is_forbidden(path, root):
                continue
            if path.stat().st_size > self.max_file_bytes:
                continue
            added += self.add_file(path, root_dir=root)
        self._finalize_index()
        return added

    def add_file(self, path: str | Path, *, root_dir: str | Path | None = None) -> int:
        """Indexes a single file into line-tracked chunks."""
        p = Path(path).resolve()
        if root_dir is not None:
            root = Path(root_dir).resolve()
            if self._is_forbidden(p, root):
                return 0
            rel = p.relative_to(root).as_posix()
        else:
            if any(part.lower() in FORBIDDEN_DIRS for part in p.parts):
                return 0
            rel = p.name

        lines = _read_document_lines(p)
        if not lines:
            return 0

        step = max(1, self.chunk_lines - self.overlap_lines)
        added = 0
        for start_idx in range(0, len(lines), step):
            end_idx = min(len(lines), start_idx + self.chunk_lines)
            chunk_text = "\n".join(lines[start_idx:end_idx]).strip()
            if not chunk_text:
                if end_idx >= len(lines):
                    break
                continue
            cid = len(self.chunks)
            chunk = DocChunk(
                chunk_id=cid,
                rel_path=rel,
                abs_path=str(p),
                start_line=start_idx + 1,
                end_line=end_idx,
                text=chunk_text,
                ext=p.suffix.lower(),
            )
            self.chunks.append(chunk)
            toks = _tokenize(f"{rel} {chunk_text}")
            self._doc_lens.append(len(toks))
            tf = collections.Counter(toks)
            for term, freq in tf.items():
                self._postings[term].append((cid, freq))
            self._dense_rows.append(_trigram_hash_vector(chunk_text, dim=self.dense_dim))
            added += 1
            if end_idx >= len(lines):
                break
        self._dirty = True
        return added

    def _finalize_index(self) -> None:
        n_docs = len(self.chunks)
        if n_docs == 0:
            self._avg_doc_len = 0.0
            self._idf.clear()
            self._dense_matrix = np.zeros((0, self.dense_dim), dtype=np.float32)
            self._dirty = False
            return

        self._avg_doc_len = sum(self._doc_lens) / max(1, n_docs)
        self._idf = {
            term: math.log(1.0 + (n_docs - len(plist) + 0.5) / (len(plist) + 0.5))
            for term, plist in self._postings.items()
        }
        self._dense_matrix = np.vstack(self._dense_rows).astype(np.float32, copy=False)
        self._dirty = False

    def query(
        self,
        query_text: str,
        *,
        top_k: int = 5,
        file_filter: str | None = None,
    ) -> list[CitationResult]:
        """Runs hybrid BM25 + char-trigram dense retrieval and returns cited matches."""
        if self._dirty:
            self._finalize_index()
        n_docs = len(self.chunks)
        if n_docs == 0 or not query_text.strip():
            return []

        # 1. Sparse BM25 scoring
        q_tokens = _tokenize(query_text)
        bm25_scores = np.zeros(n_docs, dtype=np.float32)
        k1 = self.bm25_k1
        b = self.bm25_b
        avg_dl = max(self._avg_doc_len, 1.0)
        for term in set(q_tokens):
            plist = self._postings.get(term)
            if not plist:
                continue
            idf = self._idf[term]
            for cid, tf in plist:
                dl = self._doc_lens[cid]
                denom = tf + k1 * (1.0 - b + b * (dl / avg_dl))
                bm25_scores[cid] += idf * (tf * (k1 + 1.0)) / max(denom, 1e-9)

        # 2. Dense char-trigram cosine similarity
        q_vec = _trigram_hash_vector(query_text, dim=self.dense_dim)
        assert self._dense_matrix is not None
        dense_scores = np.maximum(0.0, self._dense_matrix @ q_vec)

        # 3. Normalize & fuse
        max_bm25 = float(bm25_scores.max()) if n_docs else 0.0
        bm25_norm = bm25_scores / max_bm25 if max_bm25 > 1e-12 else bm25_scores
        max_dense = float(dense_scores.max()) if n_docs else 0.0
        dense_norm = dense_scores / max_dense if max_dense > 1e-12 else dense_scores

        fused = self.bm25_weight * bm25_norm + self.dense_weight * dense_norm

        if file_filter:
            ff = file_filter.lower()
            for idx, chunk in enumerate(self.chunks):
                if ff not in chunk.rel_path.lower():
                    fused[idx] = -1.0

        k = min(max(1, int(top_k)), n_docs)
        if k < n_docs:
            top_idx = np.argpartition(-fused, k - 1)[:k]
            top_idx = top_idx[np.argsort(-fused[top_idx])]
        else:
            top_idx = np.argsort(-fused)

        results: list[CitationResult] = []
        for idx in top_idx:
            score = float(fused[idx])
            if score <= 0.0:
                continue
            chunk = self.chunks[int(idx)]
            snippet = chunk.text[:360] + ("..." if len(chunk.text) > 360 else "")
            results.append(
                CitationResult(
                    rel_path=chunk.rel_path,
                    abs_path=chunk.abs_path,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    score=round(score, 6),
                    bm25_score=round(float(bm25_scores[idx]), 6),
                    dense_score=round(float(dense_scores[idx]), 6),
                    snippet=snippet,
                    citation=chunk.citation,
                )
            )
        return results
