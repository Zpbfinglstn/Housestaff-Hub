"""Tests for fellows.active and fellows.training_year through schema + API."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestFellowFields:
    def test_create_defaults_active_true_training_year_null(self, client):
        resp = client.post("/api/fellows", json={"name": "Plain Fellow"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["active"] is True
        assert data["training_year"] is None

    def test_create_with_training_year(self, client):
        resp = client.post(
            "/api/fellows",
            json={"name": "PGY2 Fellow", "role": "fellow", "training_year": 2},
        )
        assert resp.status_code == 201
        assert resp.json()["training_year"] == 2

    def test_create_inactive(self, client):
        resp = client.post(
            "/api/fellows",
            json={"name": "Alumni Fellow", "active": False, "training_year": 5},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["active"] is False
        assert data["training_year"] == 5

    def test_update_active_and_training_year(self, client):
        created = client.post("/api/fellows", json={"name": "Updatable"}).json()
        resp = client.put(
            f"/api/fellows/{created['id']}",
            json={"active": False, "training_year": 3},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["active"] is False
        assert data["training_year"] == 3

    def test_explicit_null_training_year_clears_it(self, client):
        created = client.post("/api/fellows", json={"name": "Clearable", "training_year": 2}).json()
        resp = client.put(f"/api/fellows/{created['id']}", json={"training_year": None})
        assert resp.status_code == 200
        assert resp.json()["training_year"] is None
        # Omitting the field entirely leaves whatever is stored alone.
        client.put(f"/api/fellows/{created['id']}", json={"training_year": 4})
        resp = client.put(f"/api/fellows/{created['id']}", json={"active": True})
        assert resp.json()["training_year"] == 4

    def test_list_exposes_new_fields(self, client):
        client.post("/api/fellows", json={"name": "Listed", "training_year": 1})
        data = client.get("/api/fellows").json()
        by_name = {f["name"]: f for f in data["fellows"]}
        assert by_name["Listed"]["training_year"] == 1
        assert by_name["Listed"]["active"] is True

    def test_no_default_fellows_seeded(self, client):
        """The app must not seed default fellows anymore."""
        data = client.get("/api/fellows").json()
        assert data["fellows"] == []

    def test_model_columns_exist(self, db_session):
        from models import Fellow

        f = Fellow(name="Column Check", training_year=4)
        db_session.add(f)
        db_session.commit()
        db_session.refresh(f)
        assert f.active is True  # column default
        assert f.training_year == 4