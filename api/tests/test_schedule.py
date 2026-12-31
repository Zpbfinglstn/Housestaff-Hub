import uuid
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from helpers import add_presentation  # noqa: E402


class TestSchedule:
    def test_create_presentation(self, client, db_session):
        from models import Article
        article = Article(title="Test Article", abstract="Abstract", status="in_pool")
        db_session.add(article)
        db_session.commit()

        response = client.post("/api/schedule", json={
            "article_id": str(article.id),
            "fellow_name": "Dr. Smith",
            "date": "2026-09-01",
        })
        assert response.status_code == 201
        data = response.json()
        assert data["fellow_name"] == "Dr. Smith"
        assert data["message"] == "Presentation scheduled"

    def test_duplicate_booking_rejected(self, client, db_session):
        from models import Article
        from datetime import date
        article = Article(title="Test Article", abstract="Abstract", status="in_pool")
        db_session.add(article)
        db_session.commit()

        add_presentation(db_session, "Dr. Smith", date(2026, 9, 1), article.id)

        response = client.post("/api/schedule", json={
            "article_id": str(article.id),
            "fellow_name": "Dr. Smith",
            "date": "2026-09-01",
        })
        assert response.status_code == 409

    def test_fellow_can_move_a_presentation_only_if_the_chief_opened_it(
            self, client, fellow_client, db_session):
        from datetime import date

        pres = add_presentation(db_session, "Dr. Smith", date(2026, 9, 1))
        url = f"/api/schedule/{pres.id}"
        assert fellow_client.put(url, json={"date": "2026-09-15"}).status_code == 403
        client.put(f"/api/conferences/series/{pres.series_id}", json={"trainees_can_schedule": True})

        response = fellow_client.put(f"/api/schedule/{pres.id}", json={"date": "2026-09-15"})
        assert response.status_code == 200, response.text
        db_session.refresh(pres)
        assert pres.date == date(2026, 9, 15)

    def test_schedule_year(self, client, db_session):
        response = client.get("/api/schedule?year=2026")
        assert response.status_code == 200
        data = response.json()
        assert data["year"] == 2026
        assert "presentations" in data
        assert "unassigned_dates" in data

    def test_upcoming_schedule(self, client):
        response = client.get("/api/schedule/upcoming")
        assert response.status_code == 200
        data = response.json()
        assert "upcoming" in data
        assert "next_3_presentations" in data
