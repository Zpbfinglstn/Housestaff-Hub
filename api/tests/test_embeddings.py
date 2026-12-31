import pytest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


class TestEmbeddings:
    @pytest.mark.skipif(
        not os.environ.get("RUN_EMBEDDING_TESTS"),
        reason="Embedding tests require model download (set RUN_EMBEDDING_TESTS=1 to enable)",
    )
    def test_model_loads(self):
        from services.embedding_service import EmbeddingService
        service = EmbeddingService()
        assert service.model is not None

    @pytest.mark.skipif(
        not os.environ.get("RUN_EMBEDDING_TESTS"),
        reason="Embedding tests require model download (set RUN_EMBEDDING_TESTS=1 to enable)",
    )
    def test_encode_text_returns_vector(self):
        from services.embedding_service import EmbeddingService
        service = EmbeddingService()
        vector = service.encode_text("Test sentence.")
        assert len(vector) == 384
        assert all(isinstance(x, float) for x in vector)

    @pytest.mark.skipif(
        not os.environ.get("RUN_EMBEDDING_TESTS"),
        reason="Embedding tests require model download (set RUN_EMBEDDING_TESTS=1 to enable)",
    )
    def test_cosine_similarity_ranking(self):
        from services.embedding_service import EmbeddingService
        service = EmbeddingService()
        v1 = service.encode_text("GLP-1 receptor agonists for diabetes")
        v2 = service.encode_text("Glucagon-like peptide-1 therapy")
        v3 = service.encode_text("Colonoscopy screening guidelines")
        sim_12 = sum(a * b for a, b in zip(v1, v2))
        sim_13 = sum(a * b for a, b in zip(v1, v3))
        assert sim_12 > sim_13
