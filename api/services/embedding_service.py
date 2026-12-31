"""Semantic embeddings via fastembed (ONNX Runtime — no torch, no server).

The model is loaded lazily on first use and cached for the process. When
``SEMANTIC_SEARCH`` is off, fastembed is unavailable, or the model cannot be
loaded (e.g. offline with no cache), :func:`get_embedder` returns ``None``
and callers fall back to ranked keyword search. Tests inject a fake embedder
via :func:`set_embedder` and never touch the network.
"""

import math

from config import settings


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two equal-length vectors (0.0 on degenerate input)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class EmbeddingService:
    """fastembed-backed embedder with lazy model load."""

    def __init__(self, model_name: str | None = None):
        self._model_name = model_name or settings.EMBEDDING_MODEL
        self._model = None

    @property
    def model(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(self._model_name, lazy_load=True)
        return self._model

    def encode_text(self, text: str) -> list[float]:
        vector = next(iter(self.model.embed([text])))
        return [float(x) for x in vector]

    def chunk_text(self, text: str, chunk_size: int | None = None) -> list[str]:
        if chunk_size is None:
            chunk_size = settings.EMBEDDING_CHUNK_SIZE
        words = text.split()
        chunks = []
        for i in range(0, len(words), chunk_size):
            chunks.append(" ".join(words[i : i + chunk_size]))
        return chunks if chunks else [text]

    def embed_article(self, title: str, abstract: str) -> list[tuple[str, list[float]]]:
        text = f"{title}. {abstract}"
        chunks = self.chunk_text(text)
        vectors = list(self.model.embed(chunks))
        return [(chunk, [float(x) for x in vec]) for chunk, vec in zip(chunks, vectors)]


_embedder: EmbeddingService | None = None
_embedder_override: object | None = None
_embedder_failed = False


def get_embedder():
    """Return the active embedder, or ``None`` when semantic search is off
    or the model is unavailable."""
    global _embedder, _embedder_failed
    if _embedder_override is not None:
        return _embedder_override
    if not settings.SEMANTIC_SEARCH:
        return None
    if _embedder is None and not _embedder_failed:
        try:
            candidate = EmbeddingService()
            candidate.encode_text("warmup")  # forces model load / download
            _embedder = candidate
        except Exception:
            _embedder = None
            _embedder_failed = True
    return _embedder


def set_embedder(embedder) -> None:
    """Install a test double (``None`` restores default behavior)."""
    global _embedder_override
    _embedder_override = embedder