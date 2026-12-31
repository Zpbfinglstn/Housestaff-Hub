"""Semantic search + similar-articles tests with a fake embedder.

Never touches the network or downloads a model: a deterministic bag-of-words
fake is injected via ``set_embedder``. With no embedder installed, search must
fall back to ranked keyword matching.
"""

import json
import sys
import os
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest


class FakeEmbedder:
    """Deterministic bag-of-words embedder over a tiny vocabulary."""

    VOCAB = ["diabetes", "colonoscopy", "therapy", "screening", "guidelines"]

    def encode_text(self, text):
        words = text.lower().split()
        return [float(words.count(w)) for w in self.VOCAB]

    def embed_article(self, title, abstract):
        text = f"{title}. {abstract}"
        return [(text, self.encode_text(text))]


@pytest.fixture
def fake_embedder():
    from services.embedding_service import set_embedder

    embedder = FakeEmbedder()
    set_embedder(embedder)
    yield embedder
    set_embedder(None)


def _create_article(client, title, abstract, status="in_pool"):
    article_id = str(uuid.uuid4())
    resp = client.put(
        f"/api/articles/{article_id}",
        json={"title": title, "abstract": abstract, "status": status},
    )
    assert resp.status_code == 200, resp.text
    return article_id


class TestSemanticSearch:
    def test_embeddings_stored_as_json(self, client, db_session, fake_embedder):
        from models import Document

        article_id = _create_article(
            client, "Diabetes therapy review", "Outcomes of diabetes therapy."
        )
        docs = db_session.query(Document).filter(Document.article_id == article_id).all()
        assert docs, "expected document chunks with stored vectors"
        for doc in docs:
            vector = json.loads(doc.embedding)
            assert isinstance(vector, list)
            assert len(vector) == len(FakeEmbedder.VOCAB)

    def test_semantic_search_ranks_by_similarity(self, client, fake_embedder):
        _create_article(client, "Diabetes therapy review", "Outcomes of diabetes therapy.")
        _create_article(client, "Colonoscopy screening guidelines", "Screening recommendations.")

        resp = client.get("/api/search", params={"q": "diabetes therapy"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_results"] == 2
        # The diabetes article's vector overlaps the query; colonoscopy's does not.
        assert data["results"][0]["title"] == "Diabetes therapy review"
        assert data["results"][0]["similarity"] > data["results"][1]["similarity"]

    def test_similar_articles_uses_stored_vectors(self, client, fake_embedder):
        a = _create_article(client, "Diabetes therapy review", "Outcomes of diabetes therapy.")
        b = _create_article(client, "Diabetes therapy advances", "New diabetes therapy data.")
        _create_article(client, "Colonoscopy screening", "Screening colonoscopy guidelines.")

        resp = client.get(f"/api/articles/{a}")
        assert resp.status_code == 200
        similar = resp.json()["similar_articles"]
        assert similar, "expected similar articles from stored vectors"
        by_id = {s["id"]: s for s in similar}
        assert by_id[b]["similarity"] > 0
        # The colonoscopy article shares no vocabulary → similarity 0.
        assert all(s["similarity"] == 0 for s in similar if s["id"] != b)

    def test_keyword_fallback_without_embedder(self, client, db_session):
        """No embedder installed → ranked keyword search still works."""
        from services.embedding_service import get_embedder

        assert get_embedder() is None  # semantic search off in tests

        _create_article(client, "Diabetes therapy review", "Outcomes of diabetes therapy.")
        _create_article(client, "Colonoscopy screening", "Screening recommendations.")

        resp = client.get("/api/search", params={"q": "diabetes"})
        assert resp.status_code == 200
        data = resp.json()
        titles = [r["title"] for r in data["results"]]
        assert "Diabetes therapy review" in titles
        # Title match ranks before abstract-only match.
        assert titles.index("Diabetes therapy review") == 0

    def test_regenerate_returns_false_without_embedder(self, client, db_session):
        article_id = _create_article(client, "No vectors here", "Abstract text.")
        resp = client.put(
            f"/api/articles/{article_id}",
            json={"title": "No vectors here edited"},
        )
        assert resp.status_code == 200
        assert resp.json()["embeddings_regenerated"] is False


class TestReindexCommand:
    """``python -m manage reindex`` fills in the vectors articles are missing."""

    def test_fills_articles_without_vectors(self, client, db_session, fake_embedder):
        import argparse

        from manage import reindex
        from models import Article, Document

        # Created while no embedder was installed: no document rows at all.
        bare = Article(
            title="Diabetes therapy review",
            abstract="Outcomes of diabetes therapy.",
            status="in_pool",
        )
        db_session.add(bare)
        db_session.commit()
        assert db_session.query(Document).filter(
            Document.article_id == bare.id).count() == 0

        reindex(argparse.Namespace(all=False))

        docs = db_session.query(Document).filter(
            Document.article_id == bare.id).all()
        assert docs and all(d.embedding for d in docs)

    def test_skips_embedded_articles_unless_all(self, client, db_session, fake_embedder):
        import argparse

        from manage import reindex
        from models import Document

        article_id = _create_article(client, "Colonoscopy screening",
                                     "Screening guidelines.")
        before = {d.id for d in db_session.query(Document).filter(
            Document.article_id == article_id)}
        assert before

        reindex(argparse.Namespace(all=False))
        untouched = {d.id for d in db_session.query(Document).filter(
            Document.article_id == article_id)}
        assert untouched == before  # already embedded: left alone

        reindex(argparse.Namespace(all=True))
        rebuilt = {d.id for d in db_session.query(Document).filter(
            Document.article_id == article_id)}
        assert rebuilt and rebuilt != before  # regenerated with fresh ids

    def test_refuses_without_an_embedder(self, client, db_session):
        import argparse

        from manage import reindex

        # SEMANTIC_SEARCH is off in tests and no fake is installed.
        with pytest.raises(SystemExit):
            reindex(argparse.Namespace(all=False))