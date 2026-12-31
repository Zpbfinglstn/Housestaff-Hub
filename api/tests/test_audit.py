"""Endpoint tests for the /api/audit change-tracking log."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import uuid

VALID_CSV = """Ā,Mon Aug 31,Tues Sept 1,Wed Sept 2,Thurs Sept 3,Fri Sept 4,
Jordan (PTO),PTO,PTO,PTO,PTO,PTO,
Riley (GEN IBD),Rivera Scope AM / Fellow Clinic PM,Colorectal Clinic,Rivera Clinic,Rivera Scope / Rivera Clinic,Rivera Clinic,
"""

SECOND_CSV = """Ā,Mon Oct 5,
Jordan (Research),Research,
"""


def _upload(client, content, filename="schedule.csv"):
    return client.post(
        "/api/rotations/upload",
        files={"file": (filename, content.encode("utf-8"), "text/csv")},
    )


class TestAuditLog:
    def test_empty_log(self, client):
        response = client.get("/api/audit")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["entries"] == []

    def test_article_lifecycle_is_logged(self, client):
        article_id = str(uuid.uuid4())
        assert client.put(
            f"/api/articles/{article_id}",
            json={"title": "Original Title", "abstract": "Abstract text."},
        ).status_code == 200
        assert client.put(
            f"/api/articles/{article_id}",
            json={"status": "presented"},
        ).status_code == 200
        assert client.delete(f"/api/articles/{article_id}").status_code == 200

        data = client.get("/api/audit", params={"entity": "article"}).json()
        actions = {(e["action"], e["entity_id"]) for e in data["entries"]}
        assert ("create", article_id) in actions
        assert ("update", article_id) in actions
        assert ("delete", article_id) in actions

        # The delete entry keeps the pre-deletion state for rollback.
        delete_entry = next(
            e for e in data["entries"] if e["action"] == "delete" and e["entity_id"] == article_id
        )
        assert delete_entry["before"]["title"] == "Original Title"
        assert delete_entry["after"] is None

        # The update entry captures before/after.
        update_entry = next(
            e for e in data["entries"] if e["action"] == "update" and e["entity_id"] == article_id
        )
        assert update_entry["before"]["status"] != "presented"
        assert update_entry["after"]["status"] == "presented"

    def test_article_delete_redacts_the_abstract(self, client):
        """The delete entry keeps id and title; earlier entries lose the abstract."""
        article_id = str(uuid.uuid4())
        assert client.put(
            f"/api/articles/{article_id}",
            json={"title": "Secret Trial", "abstract": "Hidden abstract text."},
        ).status_code == 200
        assert client.put(
            f"/api/articles/{article_id}", json={"status": "presented"}
        ).status_code == 200
        assert client.delete(f"/api/articles/{article_id}").status_code == 200

        entries = client.get(
            "/api/audit", params={"entity": "article", "entity_id": article_id}
        ).json()["entries"]
        delete_entry = next(e for e in entries if e["action"] == "delete")
        # Who and when stay; the abstract does not.
        assert delete_entry["before"] == {"id": article_id, "title": "Secret Trial"}
        assert delete_entry["after"] is None
        assert delete_entry["actor_role"] == "chief"
        assert delete_entry["created_at"]
        for entry in entries:
            for side in ("before", "after"):
                blob = entry[side]
                if isinstance(blob, dict) and "abstract" in blob:
                    assert blob["abstract"] == "[redacted]", entry["action"]

    def test_label_delete_is_logged(self, client):
        created = client.post(
            "/api/labels", json={"name": "Temporary Label", "color": "#123456"}
        ).json()
        assert client.delete(f"/api/labels/{created['id']}").status_code == 200

        data = client.get("/api/audit", params={"entity": "label"}).json()
        assert any(
            e["action"] == "create" and e["entity_id"] == created["id"] for e in data["entries"]
        )
        delete_entry = next(
            e for e in data["entries"] if e["action"] == "delete" and e["entity_id"] == created["id"]
        )
        assert delete_entry["before"]["name"] == "Temporary Label"

    def test_rotation_replace_keeps_full_previous_schedule(self, client):
        assert _upload(client, VALID_CSV).status_code == 200
        assert _upload(client, SECOND_CSV, filename="october.csv").status_code == 200

        data = client.get("/api/audit", params={"entity": "rotation"}).json()
        entries = data["entries"]
        assert len(entries) == 2
        # Newest first: the replacement, then the original upload.
        replacement = entries[0]
        assert replacement["action"] == "replace"
        # before must contain the full previous schedule JSON (for re-upload).
        assert "Jordan" in replacement["before"][0]["schedule_json"]
        assert "Riley" in replacement["before"][0]["schedule_json"]
        # after holds the new schedule.
        assert "October" in replacement["after"]["month_label"] or "october" in replacement["after"].get("source_filename", "")

    def test_filters_action_and_since_and_limit(self, client):
        assert client.put(
            f"/api/articles/{uuid.uuid4()}",
            json={"title": "A", "abstract": "B"},
        ).status_code == 200
        assert client.post("/api/labels", json={"name": "Another Label"}).status_code == 200

        creates = client.get("/api/audit", params={"action": "create"}).json()
        assert creates["total"] >= 2
        assert all(e["action"] == "create" for e in creates["entries"])

        articles_only = client.get("/api/audit", params={"entity": "article"}).json()
        assert all(e["entity"] == "article" for e in articles_only["entries"])

        limited = client.get("/api/audit", params={"limit": 1}).json()
        assert limited["limit"] == 1
        assert len(limited["entries"]) == 1
        assert limited["total"] >= 2

        # A future since date returns nothing.
        future = client.get("/api/audit", params={"since": "2999-01-01T00:00:00"}).json()
        assert future["total"] == 0

    def test_before_after_are_parsed_json(self, client):
        article_id = str(uuid.uuid4())
        assert client.put(
            f"/api/articles/{article_id}",
            json={"title": "JSON check", "abstract": "Abstract."},
        ).status_code == 200
        entry = client.get(
            "/api/audit", params={"entity": "article", "action": "create"}
        ).json()["entries"][0]
        # before/after are returned as parsed objects, not raw strings.
        assert isinstance(entry["after"], dict)
        assert entry["after"]["title"] == "JSON check"
        assert entry["before"] is None

    def test_since_and_until_bracket_the_window(self, client):
        from datetime import datetime, timedelta

        assert client.put(
            f"/api/articles/{uuid.uuid4()}",
            json={"title": "A", "abstract": "B"},
        ).status_code == 200
        now = datetime.utcnow()
        # A window that ends before the entry: nothing. One that brackets it: the entry.
        old = client.get("/api/audit", params={"until": (now - timedelta(hours=1)).isoformat()}).json()
        assert old["total"] == 0
        recent = client.get(
            "/api/audit",
            params={"since": (now - timedelta(hours=1)).isoformat(),
                    "until": (now + timedelta(hours=1)).isoformat()},
        ).json()
        assert recent["total"] >= 1
        assert all(e["action"] == "create" for e in recent["entries"])
        # An unparseable timestamp is refused, not silently ignored.
        assert client.get("/api/audit", params={"until": "not-a-date"}).status_code == 422

    def test_feed_token_and_hash_never_reach_the_log(self, client):
        """The rotation is recorded; the token and its hash are not."""
        from services import feed as feed_service

        created = client.post("/api/feed/token")
        assert created.status_code == 200
        token = created.json()["token"]
        digest = feed_service.hash_token(token)
        text = client.get("/api/audit").text
        assert token not in text
        assert digest not in text
        entries = client.get("/api/audit", params={"entity": "feed_token"}).json()["entries"]
        assert any(e["action"] == "create" for e in entries)

    def test_secret_named_fields_are_stripped_from_old_entries(self, client, db_session):
        """Legacy rows cannot leak a hash through the API either."""
        import json

        from models import AuditLog

        db_session.add(AuditLog(
            entity="credential", entity_id="chief", action="update",
            actor_role="chief",
            before=json.dumps({"password_hash": "scrypt$2b$12$abc", "name": "Chief",
                               "nested": [{"token_hash": "deadbeef", "note": "Keep"}]}),
            after=json.dumps({"secret_key": "***", "title": "Keep"}),
        ))
        db_session.commit()
        entry = client.get("/api/audit", params={"entity": "credential"}).json()["entries"][0]
        assert entry["before"]["password_hash"] == "[redacted]"
        assert entry["before"]["name"] == "Chief"
        assert entry["before"]["nested"][0]["token_hash"] == "[redacted]"
        assert entry["before"]["nested"][0]["note"] == "Keep"
        assert entry["after"]["secret_key"] == "[redacted]"
        assert entry["after"]["title"] == "Keep"
