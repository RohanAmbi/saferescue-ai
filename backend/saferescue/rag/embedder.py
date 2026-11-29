"""Embedding backends. BGE (production) and a deterministic hashing embedder (unit tests only)."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np

# Recommended query instruction for bge-*-en-v1.5 retrieval (passages are encoded without it).
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    name: str
    dim: int

    def encode_passages(self, texts: list[str]) -> np.ndarray: ...

    def encode_query(self, text: str) -> np.ndarray: ...


class BGEEmbedder:
    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", device: str = "cpu"):
        from sentence_transformers import SentenceTransformer  # heavy import, keep lazy

        self.name = model_name
        self._model = SentenceTransformer(model_name, device=device)
        self.dim = self._model.get_sentence_embedding_dimension()

    def encode_passages(self, texts: list[str]) -> np.ndarray:
        return self._model.encode(
            texts, batch_size=32, normalize_embeddings=True, show_progress_bar=len(texts) > 200
        ).astype("float32")

    def encode_query(self, text: str) -> np.ndarray:
        return self._model.encode([BGE_QUERY_PREFIX + text], normalize_embeddings=True).astype("float32")


class HashingEmbedder:
    """Bag-of-words feature hashing. Fast and dependency-free; NOT for real retrieval quality."""

    def __init__(self, dim: int = 512):
        self.name = f"hashing-{dim}"
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype="float32")
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def encode_passages(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), "float32")

    def encode_query(self, text: str) -> np.ndarray:
        return self._vec(text)[None, :]
