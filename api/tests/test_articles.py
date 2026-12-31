import uuid
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


class TestArticlesCRUD:
    def test_create_article(self, client, db_session):
        article_id = str(uuid.uuid4())
        response = client.put(
            f"/api/articles/{article_id}",
            json={
                "title": "Test Article",
                "abstract": "Test abstract text.",
                "status": "in_pool",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == article_id

    def test_update_article(self, client, db_session):
        from models import Article
        article = Article(title="Original Title", abstract="Original abstract", status="in_pool")
        db_session.add(article)
        db_session.commit()

        response = client.put(
            f"/api/articles/{article.id}",
            json={
                "title": "Updated Title",
                "is_recommended": True,
            },
        )
        assert response.status_code == 200
        # Verify update via GET
        get_response = client.get(f"/api/articles/{article.id}")
        assert get_response.status_code == 200
        data = get_response.json()
        assert data["title"] == "Updated Title"
        assert data["is_recommended"] is True

    def test_get_article_not_found(self, client):
        response = client.get("/api/articles/nonexistent-id")
        assert response.status_code == 404

    def test_list_articles_empty(self, client):
        response = client.get("/api/articles")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["articles"] == []

    def test_list_articles_with_filters(self, client, db_session):
        from models import Article
        for i in range(3):
            article = Article(
                title=f"Article {i}",
                abstract=f"Abstract {i}",
                status="in_pool",
                is_recommended=(i % 2 == 0),
            )
            db_session.add(article)
        db_session.commit()

        response = client.get("/api/articles?status=in_pool&pool=recommended")
        assert response.status_code == 200
        data = response.json()
        for article in data["articles"]:
            assert article["is_recommended"] is True

    def test_pool_filtering(self, client, db_session):
        from models import Article
        db_session.add(Article(title="Rec Only", abstract="a", status="in_pool", is_recommended=True))
        db_session.add(Article(title="Req Only", abstract="b", status="in_pool", is_required=True))
        db_session.add(Article(title="Both", abstract="c", status="in_pool", is_recommended=True, is_required=True))
        db_session.commit()

        # Recommended only
        resp = client.get("/api/articles?pool=recommended")
        assert resp.status_code == 200
        assert resp.json()["total"] == 2  # Rec Only + Both

        # Required only
        resp = client.get("/api/articles?pool=required")
        assert resp.status_code == 200
        assert resp.json()["total"] == 2  # Req Only + Both

    def test_delete_article(self, client, db_session):
        from models import Article
        article = Article(title="To Delete", abstract="Will be deleted.", status="in_pool")
        db_session.add(article)
        db_session.commit()

        response = client.delete(f"/api/articles/{article.id}")
        assert response.status_code == 200
        assert response.json()["message"] == "Article deleted"

        # Verify it's gone
        response = client.get(f"/api/articles/{article.id}")
        assert response.status_code == 404

    def test_delete_article_with_presentations(self, client, db_session):
        from helpers import add_presentation
        from models import Article
        from datetime import date
        article = Article(title="Has Presentations", abstract="Abstract", status="presented")
        db_session.add(article)
        db_session.commit()
        pres = add_presentation(db_session, "Dr. X", date(2026, 9, 1), article.id)
        pres_id = pres.id

        response = client.delete(f"/api/articles/{article.id}")
        assert response.status_code == 200

        # The session is preserved without the article (soft unlink, not cascade delete)
        assert response.json()["deleted_presentation_count"] == 1
        db_session.expire_all()
        assert pres.articles == []
        assert pres.id == pres_id  # still exists
        assert pres.presenters[0].display_name == "Dr. X"

    def test_upload_rejects_non_pdf(self, client):
        response = client.post(
            "/api/articles/upload",
            files={"file": ("test.txt", b"hello world", "text/plain")},
        )
        assert response.status_code == 415

    def test_upload_rejects_empty_file(self, client):
        response = client.post(
            "/api/articles/upload",
            files={"file": ("empty.pdf", b"", "application/pdf")},
        )
        assert response.status_code == 400

    def test_dedup_check(self, client, db_session):
        from models import Article
        article = Article(title="Test Article", abstract="Abstract", status="in_pool")
        db_session.add(article)
        db_session.commit()

        response = client.get("/api/articles/check?title=Test+Article")
        assert response.status_code == 200
        data = response.json()
        assert "matches" in data
        assert len(data["matches"]) >= 1

    def test_pagination(self, client, db_session):
        from models import Article
        for i in range(15):
            db_session.add(Article(title=f"Article {i}", abstract=f"Abstract {i}", status="in_pool"))
        db_session.commit()

        response = client.get("/api/articles?limit=5&offset=5")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 15
        assert len(data["articles"]) == 5


class TestArticleDeletionCleanup:
    """Deleting an article takes its PDF, vectors and log text with it."""

    def _stored_pdf(self, db_session, article):
        """Write a real file into UPLOAD_DIR and point ``article`` at it."""
        from config import settings

        name = uuid.uuid4().hex + ".pdf"
        os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
        path = os.path.join(settings.UPLOAD_DIR, name)
        with open(path, "wb") as handle:
            handle.write(b"%PDF-1.4 test")
        article.pdf_url = f"/api/files/{name}"
        db_session.commit()
        return path

    def test_delete_removes_the_stored_pdf(self, client, db_session):
        from models import Article

        article = Article(title="To Delete", abstract="Abstract.", status="in_pool")
        db_session.add(article)
        db_session.commit()
        path = self._stored_pdf(db_session, article)

        assert client.delete(f"/api/articles/{article.id}").status_code == 200
        assert not os.path.exists(path)

    def test_delete_keeps_a_pdf_another_article_still_uses(self, client, db_session):
        from models import Article

        first = Article(title="First", abstract="First.", status="in_pool")
        second = Article(title="Second", abstract="Second.", status="in_pool")
        db_session.add_all([first, second])
        db_session.commit()
        path = self._stored_pdf(db_session, first)
        second.pdf_url = first.pdf_url
        db_session.commit()

        assert client.delete(f"/api/articles/{first.id}").status_code == 200
        assert os.path.exists(path), "the second article still serves this file"
        assert client.delete(f"/api/articles/{second.id}").status_code == 200
        assert not os.path.exists(path)

    def test_delete_leaves_external_pdf_urls_alone(self, client, db_session):
        from models import Article

        article = Article(title="External", abstract="External.", status="in_pool",
                          pdf_url="https://example.org/paper.pdf")
        db_session.add(article)
        db_session.commit()
        assert client.delete(f"/api/articles/{article.id}").status_code == 200

    def test_delete_never_touches_paths_outside_uploads(self, client, db_session):
        """A hand-set pdf_url that tries to escape UPLOAD_DIR is ignored."""
        from models import Article

        article = Article(title="Evil", abstract="Evil.", status="in_pool",
                          pdf_url="/api/files/../../secret.pdf")
        db_session.add(article)
        db_session.commit()
        assert client.delete(f"/api/articles/{article.id}").status_code == 200

    def test_delete_removes_documents_and_vectors(self, client, db_session):
        from models import Article, Document

        article = Article(title="Vector Study", abstract="Abstract.", status="in_pool")
        db_session.add(article)
        db_session.commit()
        db_session.add(Document(article_id=article.id, chunk_text="chunk",
                                chunk_index=0, embedding="[0.1, 0.2]"))
        db_session.commit()

        assert client.delete(f"/api/articles/{article.id}").status_code == 200
        assert db_session.query(Document).filter(
            Document.article_id == article.id).count() == 0
