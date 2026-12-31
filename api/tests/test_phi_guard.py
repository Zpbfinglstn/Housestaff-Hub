"""PHI guard tests: table-driven rule checks plus API-level 422 proofs.

MUST-BLOCK / MUST-ALLOW tables come from the spec's PHI guard section; every
allowed value also appears in the existing suite's fixtures, so the tables
double as false-positive regression guards.
"""

import io
from datetime import date

import pytest

from helpers import make_pdf
from services import clock, phi_guard
from services.phi_guard import PhiViolation, check_text, find_violation
from test_rotations import VALID_CSV

# ── Rule tables ────────────────────────────────────────
# Blocked at BOTH tiers (identifiers rules apply to all fields).
MUST_BLOCK_IDENTIFIERS = [
    ("MRN 00482913", "mrn"),
    ("MRN: A1234567", "mrn"),
    ("medical record 12345", "mrn"),
    ("DOB 3/4/1961", "dob"),
    ("date of birth: 1961-03-04", "dob"),
    ("123-45-6789", "ssn"),
    ("patient name: John Smith", "patient-name-label"),
]

# Blocked at the strict tier only (user-authored note-like fields).
MUST_BLOCK_STRICT_ONLY = [
    ("call 215-555-0134", "phone-number"),
    ("(215) 555-0134", "phone-number"),
    ("54 yo M with melena", "age-sex-descriptor"),
    ("67-year-old female", "age-sex-descriptor"),
    ("rm 412 bed B", "bed-room-number"),
    ("pt Smith", "patient-reference"),
    ("12345678", "standalone-number"),
]

# Must pass at BOTH tiers. Includes DOIs, dates, IRB/PMID references and the
# free-text values used across the existing test suite.
MUST_ALLOW = [
    "10.1053/j.gastro.2024.01.015",
    "2026-12-26",
    "IRB 2026-00123",
    "IRB #832145",
    "PGY-4",
    "GEN IBD",
    "Rivera Scope AM",
    "Abstract due Jan 15, 2027",
    "n=1,204 patients",
    "Outcomes in adults 18-65 years old",
    "DDW 2027",
    "PMID 38412345",
    "PMID:38412345",
    "grant 5R01GM123456-01A",
    "Colonoscopy Complications",
    "Retrospective review of adverse events",
    "Query the database",
    "Dr. Smith",
    "Hepatitis C cirrhosis",
    "Diabetes therapy review",
    "GI Hub",
    "EX-2024-11",
    "IRB-999",
    "Rivera Scope AM / Fellow Clinic PM",
    "Colorectal Clinic",
    "Labor Day",
]


# ── Unit: rule tables ──────────────────────────────────
@pytest.mark.parametrize("text,rule", MUST_BLOCK_IDENTIFIERS)
def test_identifiers_blocked_at_both_tiers(text, rule):
    for tier in (phi_guard.IDENTIFIERS, phi_guard.STRICT):
        with pytest.raises(PhiViolation) as exc_info:
            check_text(text, tier)
        assert exc_info.value.rule_id == rule


@pytest.mark.parametrize("text,rule", MUST_BLOCK_STRICT_ONLY)
def test_strict_only_rules(text, rule):
    # Deliberate tier split: these must NOT block identifier-tier fields.
    assert find_violation(text, phi_guard.IDENTIFIERS) is None
    with pytest.raises(PhiViolation) as exc_info:
        check_text(text, phi_guard.STRICT)
    assert exc_info.value.rule_id == rule


@pytest.mark.parametrize("text", MUST_ALLOW)
def test_allowlisted_values_pass_both_tiers(text):
    for tier in (phi_guard.IDENTIFIERS, phi_guard.STRICT):
        check_text(text, tier)  # must not raise


def test_violation_message_names_rule_and_never_echoes():
    with pytest.raises(PhiViolation) as exc_info:
        check_text("MRN 00482913", phi_guard.STRICT)
    message = str(exc_info.value)
    assert "mrn" in message
    assert "00482913" not in message
    with pytest.raises(PhiViolation) as exc_info:
        check_text("123-45-6789", phi_guard.IDENTIFIERS)
    assert "123-45-6789" not in str(exc_info.value)


def test_reference_numbers_do_not_trip_standalone_rule():
    """IRB/PMID/DOI/grant references must not trip the standalone-number rule."""
    for text in ("IRB 2026-00123", "PMID 38412345", "10.1053/j.gastro.2024.01.015",
                 "grant 12345678", "NCT01234567"):
        assert find_violation(text, phi_guard.STRICT) is None


# ── API level ──────────────────────────────────────────
@pytest.fixture
def project(client):
    resp = client.post("/api/projects", json={"title": "QI project", "project_type": "qi"})
    assert resp.status_code == 201
    return resp.json()


@pytest.fixture(autouse=True)
def pin_today(monkeypatch):
    """Freeze the rotation parser's clock (same pin as test_rotations)."""
    monkeypatch.setattr(clock, "today", lambda: date(2026, 9, 7))


class TestProjectPhi:
    def test_description_with_mrn_rejected(self, client):
        resp = client.post(
            "/api/projects",
            json={"title": "QI project", "description": "Patient MRN 00482913 needs review"},
        )
        assert resp.status_code == 422
        assert "00482913" not in resp.text
        assert "mrn" in resp.text
        # The validation handler must not echo submitted values.
        assert '"input"' not in resp.text

    def test_irb_reference_and_description_allowed(self, client):
        resp = client.post(
            "/api/projects",
            json={
                "title": "QI project",
                "description": "IRB 2026-00123 approved; outcomes in adults 18-65 years old",
                "irb_reference": "IRB 2026-00123",
            },
        )
        assert resp.status_code == 201

    def test_update_description_with_phone_rejected(self, client, project):
        resp = client.put(
            f"/api/projects/{project['id']}",
            json={"description": "call 215-555-0134 for consent"},
        )
        assert resp.status_code == 422
        assert "215-555-0134" not in resp.text
        assert "phone" in resp.text


class TestTaskPhi:
    def test_task_title_with_phone_rejected(self, client, project):
        resp = client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "call 215-555-0134 about consent"},
        )
        assert resp.status_code == 422
        assert "215-555-0134" not in resp.text
        assert "phone" in resp.text

    def test_task_title_with_pmid_allowed(self, client, project):
        resp = client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "Pull PMID 38412345 for the abstract"},
        )
        assert resp.status_code == 201


class TestRotationPhi:
    def _upload(self, client, csv_text, filename="schedule.csv"):
        return client.post(
            "/api/rotations/upload",
            files={"file": (filename, csv_text.encode("utf-8"), "text/csv")},
        )

    def test_csv_cell_with_pt_name_rejected(self, client):
        resp = self._upload(client, VALID_CSV.replace("Colorectal Clinic", "pt Smith"))
        assert resp.status_code == 422
        assert "pt Smith" not in resp.text
        assert "patient-reference" in resp.text

    def test_csv_cell_with_phone_rejected(self, client):
        resp = self._upload(client, VALID_CSV.replace("Labor Day", "call 215-555-0134"))
        assert resp.status_code == 422
        assert "215-555-0134" not in resp.text

    def test_filename_with_mrn_rejected(self, client):
        resp = self._upload(client, VALID_CSV, filename="MRN 12345678.csv")
        assert resp.status_code == 422
        assert "12345678" not in resp.text
        assert "mrn" in resp.text

    def test_valid_csv_still_accepted(self, client):
        assert self._upload(client, VALID_CSV).status_code == 200


class TestUploadPhi:
    def _upload(self, client, pdf_bytes, filename="paper.pdf"):
        return client.post(
            "/api/articles/upload",
            files={"file": (filename, io.BytesIO(pdf_bytes), "application/pdf")},
        )

    def test_filename_with_mrn_rejected(self, client):
        resp = self._upload(client, make_pdf(), filename="MRN 12345678.pdf")
        assert resp.status_code == 422
        assert "12345678" not in resp.text
        assert "mrn" in resp.text

    def test_pdf_text_with_mrn_rejected(self, client):
        resp = self._upload(client, make_pdf("Case report: MRN 00482913 with melena"))
        assert resp.status_code == 422
        assert "00482913" not in resp.text
        assert "mrn" in resp.text

    def test_clean_pdf_accepted(self, client):
        assert self._upload(client, make_pdf()).status_code == 200


class TestOtherFieldsPhi:
    def test_search_query_with_mrn_rejected(self, client):
        resp = client.get("/api/search", params={"q": "MRN 00482913"})
        assert resp.status_code == 422
        assert "00482913" not in resp.text

    def test_program_name_with_mrn_rejected(self, client):
        resp = client.put("/api/settings/program_name", json={"value": "MRN 12345678 hub"})
        assert resp.status_code == 422
        assert "12345678" not in resp.text

    def test_program_name_allowed(self, client):
        assert client.put("/api/settings/program_name", json={"value": "GI Hub"}).status_code == 200

    def test_article_title_with_ssn_rejected(self, client):
        resp = client.put(
            "/api/articles/new-article",
            json={"title": "Case 123-45-6789", "abstract": "A review"},
        )
        assert resp.status_code == 422
        assert "123-45-6789" not in resp.text
        assert "ssn" in resp.text

    def test_article_abstract_age_sex_allowed(self, client):
        """Age+sex is a strict-tier rule; article text stays identifier-tier."""
        resp = client.put(
            "/api/articles/new-article-2",
            json={"title": "Melena case", "abstract": "54-year-old female presented"},
        )
        assert resp.status_code == 200

    def test_fellow_name_with_patient_label_rejected(self, client):
        resp = client.post("/api/fellows", json={"name": "patient name: Smith"})
        assert resp.status_code == 422
        assert "patient-name-label" in resp.text

    def test_label_name_with_ssn_rejected(self, client):
        resp = client.post("/api/labels", json={"name": "123-45-6789"})
        assert resp.status_code == 422
        assert "123-45-6789" not in resp.text

@pytest.mark.parametrize("text", [
    "Medical Record Number: 99812", "D.O.B. 04/12/1958", "born on 3/4/1961", "SSN 123 45 6789",
    "patient: Jane Doe", "followup on 58 M with UC", "pt in bed 12", "patient in room 4021",
])
def test_review_gaps_are_blocked(text):
    with pytest.raises(PhiViolation):
        check_text(text, "strict")


@pytest.mark.parametrize("text", [
    "Conference room 3 at noon", "Room 4021", "Pt Education handout project",
    "Bed management QI project", "Core temp 38 F protocol", "Born in 1961 era techniques",
])
def test_review_false_positives_are_allowed(text):
    check_text(text, "strict")
