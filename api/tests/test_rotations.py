"""Endpoint tests for the /api/rotations upload + retrieval flow.

The router parses with the real ``clock.today()``, so these tests pin the
parser's clock to a fixed date (2026-09-07, a Monday) to hold on any real
run date. Weekday labels in the fixtures are consistent with that year:
2026-08-31 is a Monday, 2025-08-31 is a Sunday.
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import date

import pytest

from services import clock

VALID_CSV = """Ā,Mon Aug 31,Tues Sept 1,Wed Sept 2,Thurs Sept 3,Fri Sept 4,
Jordan (PTO),PTO,PTO,PTO,PTO,PTO,
Riley (GEN IBD),Rivera Scope AM / Fellow Clinic PM,Colorectal Clinic,Rivera Clinic,Rivera Scope / Rivera Clinic,Rivera Clinic,
,,,,,,
Ā,Mon Sept 7,Tues Sept 8,Wed Sept 9,Thurs Sept 10,Fri Sept 11,
Jordan (PTO),PTO,PTO,PTO,PTO,PTO,
Riley (GEN IBD),Labor Day,Colorectal Clinic / Rivera Scope,Rivera Clinic,Rivera Scope / Rivera Clinic,Rivera Clinic AM,
"""

SECOND_CSV = """Ā,Mon Oct 5,Tues Oct 6,Wed Oct 7,Thurs Oct 8,Fri Oct 9,
Taylor (Research),Research,Research,Research,Research,Research,
"""

FIXED_TODAY = date(2026, 9, 7)  # a Monday


@pytest.fixture(autouse=True)
def pin_today(monkeypatch):
    """Freeze the parser's clock so date expectations never drift."""
    monkeypatch.setattr(clock, "today", lambda: date(2026, 9, 7))


def _upload(client, content, filename="schedule.csv"):
    return client.post(
        "/api/rotations/upload",
        files={"file": (filename, content.encode("utf-8"), "text/csv")},
    )


class TestManyPeople:
    HEADER = "Name,Mon Sep 7,Tue Sep 8\n"

    def test_everybody_on_the_same_rotation(self, client):
        names = [f"Person {chr(65 + n // 26)}{chr(65 + n % 26)}" for n in range(60)]
        text = self.HEADER + "".join(f"{name} (GI),Consults,Consults / Clinic\n" for name in names)
        response = _upload(client, text)
        assert response.status_code == 200
        assert response.json()["message"] == "Loaded September 2026 · 60 fellows"
        body = client.get("/api/rotations").json()
        assert body["fellows"] == names
        assert len(body["entries"]) == 120
        assert {entry["rotation"] for entry in body["entries"]} == {"GI"}

    def test_a_repeated_row_is_counted_once_and_mentioned(self, client):
        ada, bo = "Ada (GI),Consults,Clinic\n", "Bo (GI),Consults,Clinic\n"
        response = _upload(client, self.HEADER + ada + bo + ada)
        assert response.json()["message"] == (
            "Loaded September 2026 · 2 fellows. 1 row repeated another row and was counted once")
        assert response.json()["entry_count"] == 4
        # A whole week pasted twice.
        response = _upload(client, (self.HEADER + ada + bo + "\n") * 2)
        assert "2 rows repeated other rows and were counted once" in response.json()["message"]
        assert len(client.get("/api/rotations").json()["entries"]) == 4

    def test_one_person_on_two_rotations_in_a_week(self, client):
        response = _upload(client, self.HEADER + "Ada (GI),Consults,\nAda (Liver),,Clinic\n")
        assert response.json()["message"] == "Loaded September 2026 · 1 fellow"
        entries = client.get("/api/rotations").json()["entries"]
        assert [(e["date"], e["rotation"]) for e in entries] == [
            ("2026-09-07", "GI"), ("2026-09-08", "Liver")]


class TestSample:
    def test_the_example_can_be_uploaded_as_it_is(self, client):
        sample = client.get("/api/rotations/sample.csv")
        assert sample.status_code == 200
        assert sample.headers["content-type"].startswith("text/csv")
        assert "attachment" in sample.headers["content-disposition"]
        uploaded = _upload(client, sample.text, filename="rotation-schedule-example.csv")
        assert uploaded.status_code == 200, uploaded.text
        assert uploaded.json()["message"] == "Loaded September 2026 · 3 fellows"
        body = client.get("/api/rotations").json()
        assert body["fellows"] == ["Ada Quill", "Cy Tern", "Bo Wren"]
        assert (body["start_date"], body["end_date"]) == ("2026-09-07", "2026-09-18")
        assert len(body["entries"]) == 29  # one empty box
        both = [e for e in body["entries"] if e["date"] == "2026-09-07" and e["rotation"] == "GI Consults"]
        assert len(both) == 2

    def test_a_trainee_may_see_it_and_a_stranger_not(self, fellow_client, anon_client):
        assert fellow_client.get("/api/rotations/sample.csv").status_code == 200
        assert anon_client.get("/api/rotations/sample.csv").status_code == 401


class TestRotations:
    def test_get_without_schedule(self, client):
        response = client.get("/api/rotations")
        assert response.status_code == 200
        assert response.json() == {"has_schedule": False}

    def test_upload_valid_csv_and_retrieve(self, client):
        response = _upload(client, VALID_CSV)
        assert response.status_code == 200
        data = response.json()
        assert data["fellow_count"] == 2
        assert data["entry_count"] > 0
        assert "August" in data["month_label"] or "September" in data["month_label"]

        get = client.get("/api/rotations")
        assert get.status_code == 200
        body = get.json()
        assert body["fellows"] == ["Jordan", "Riley"]
        # "Mon Aug 31" → 2026-08-31 (Monday); 2025-08-31 is a Sunday.
        assert body["start_date"] == "2026-08-31"
        assert body["end_date"] == "2026-09-11"
        assert body["years"] == [2026]
        assert body["source_filename"] == "schedule.csv"
        # Spot-check one parsed entry.
        zubair_first = [e for e in body["entries"] if e["fellow_name"] == "Riley"][0]
        assert zubair_first["date"] == "2026-08-31"
        assert zubair_first["am"] == "Rivera Scope AM"
        assert zubair_first["pm"] == "Fellow Clinic PM"
        assert zubair_first["rotation"] == "GEN IBD"

    def test_second_upload_replaces_first(self, client):
        assert _upload(client, VALID_CSV).status_code == 200
        assert _upload(client, SECOND_CSV, filename="october.csv").status_code == 200

        body = client.get("/api/rotations").json()
        # Only the newest schedule is retained — no stale fellows carried over.
        assert body["fellows"] == ["Taylor"]
        assert body["source_filename"] == "october.csv"
        # "Mon Oct 5" → 2026-10-05 (Monday; 2025-10-05 is a Sunday).
        assert body["start_date"] == "2026-10-05"
        assert all(e["fellow_name"] == "Taylor" for e in body["entries"])

    def test_non_csv_upload_rejected(self, client):
        response = client.post(
            "/api/rotations/upload",
            files={"file": ("schedule.xlsx", b"not a csv", "application/octet-stream")},
        )
        assert response.status_code == 415

    def test_oversized_csv_rejected(self, client):
        assert _upload(client, "a,b\n" * 600_000).status_code == 413

    def test_undecodable_bytes_are_not_a_crash(self, client):
        response = client.post(
            "/api/rotations/upload", files={"file": ("schedule.csv", b"\x81\x8d,\xff\n", "text/csv")}
        )
        assert response.status_code == 400

    def test_malformed_csv_returns_400(self, client):
        response = _upload(client, "hello,world\nfoo,bar\n")
        assert response.status_code == 400
        assert "No rotation schedule found" in response.json()["detail"]