"""AI summaries of abstracts and PDFs, against the provider in tests/fake_ai.py."""

import io
import time
import uuid
from pathlib import Path

import pytest

from config import settings
from fake_ai import SUMMARY, FakeAi
from models import ArticleSummary, AuditLog
from services import ai_summaries, text_pdf

ABSTRACT = "We randomized 516 adults with upper GI bleeding to early or later endoscopy."


@pytest.fixture
def fake():
    with FakeAi() as server:
        yield server


@pytest.fixture
def use(client, fake):
    """Turn AI Assist on, with this model."""
    def turn_on(model="good-model", **changes):
        saved = client.put("/api/settings/ai", json={
            "provider": "ollama", "base_url": fake.base_url, "model": model, **changes})
        assert saved.status_code == 200, saved.text
    turn_on()
    return turn_on


def add_article(client, **fields) -> str:
    body = {"title": "Early endoscopy", "abstract": ABSTRACT, **fields}
    article_id = str(uuid.uuid4())
    assert client.put(f"/api/articles/{article_id}", json=body).status_code == 200
    return article_id


def upload(client, *pages: str) -> str:
    response = client.post("/api/articles/upload",
                           files={"file": ("paper.pdf", io.BytesIO(text_pdf.write(*pages, size=8)), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()["pdf_url"]


def finished(client, article_id: str, kind: str) -> dict:
    for _ in range(200):
        state = client.get(f"/api/articles/{article_id}/summaries").json()
        if not state[kind]["running"]:
            return state[kind]
        time.sleep(0.05)
    pytest.fail("still running")


def write(client, article_id: str, kind: str = "abstract") -> dict:
    response = client.post(f"/api/articles/{article_id}/summaries", json={"kind": kind})
    assert response.status_code == 202, response.text
    return finished(client, article_id, kind)


class TestWriting:
    def test_an_abstract(self, client, use, fake):
        article_id = add_article(client)
        fake.requests.clear()
        done = write(client, article_id)
        assert done["error"] is None
        summary = done["summary"]
        assert summary["text"] == SUMMARY
        assert (summary["provider"], summary["model"]) == ("Ollama at 127.0.0.1", "good-model-2026")
        assert not (summary["outdated"] or summary["input_cut"] or summary["output_cut"])
        question = fake.chats[0]["body"]["messages"][1]["content"]
        assert "Early endoscopy" in question and ABSTRACT in question

    def test_a_pdf(self, client, use, fake):
        pdf_url = upload(client, "First page about endoscopy", "Second page about mortality")
        article_id = add_article(client, pdf_url=pdf_url)
        fake.requests.clear()
        assert write(client, article_id, "article")["summary"]["text"] == SUMMARY
        question = fake.chats[0]["body"]["messages"][1]["content"]
        assert "First page" in question and "Second page" in question
        # Nothing about the app, the people or the file.
        assert pdf_url not in question and "Housestaff" not in str(fake.chats[0]["body"])

    def test_a_long_pdf_is_cut_and_says_so(self, client, use, fake):
        use(max_article_chars=2000)
        article_id = add_article(client, pdf_url=upload(client, *["word " * 300] * 4))
        fake.requests.clear()
        assert write(client, article_id, "article")["summary"]["input_cut"]
        assert len(fake.chats[0]["body"]["messages"][1]["content"]) < 3000

    def test_writing_again_replaces_it(self, client, use, db_session):
        article_id = add_article(client)
        write(client, article_id)
        use("cut-model")
        assert write(client, article_id)["summary"]["output_cut"]
        assert db_session.query(ArticleSummary).count() == 1

    def test_an_edited_abstract_makes_it_outdated(self, client, use):
        article_id = add_article(client)
        write(client, article_id)
        client.put(f"/api/articles/{article_id}", json={"abstract": "Another abstract"})
        assert finished(client, article_id, "abstract")["summary"]["outdated"]
        assert not write(client, article_id)["summary"]["outdated"]

    def test_extra_instructions_are_added(self, client, use, fake):
        use(extra_instructions="Write in Spanish")
        article_id = add_article(client)
        write(client, article_id)
        assert "Write in Spanish" in fake.chats[-1]["body"]["messages"][0]["content"]

    def test_markup_stays_text(self, client, use):
        use("markup-model")
        text = write(client, add_article(client))["summary"]["text"]
        assert text == "Summary\nBold <img src=x onerror=alert(1)>\n- one"

    def test_a_failure_keeps_the_old_one(self, client, use):
        article_id = add_article(client)
        write(client, article_id)
        use("broken-model")
        done = write(client, article_id)
        assert "error 500" in done["error"] and done["summary"]["text"] == SUMMARY
        use()
        assert write(client, article_id)["error"] is None

    @pytest.mark.parametrize("make,words", [
        (lambda: text_pdf.write(""), "no selectable text"),
        (lambda: text_pdf.write("Case report, MRN 00482913"), "patient information"),
        (lambda: b"%PDF-1.7 damaged", "could not be read"),
    ])
    def test_a_pdf_that_cannot_be_used(self, client, use, fake, make, words):
        """Stored by an earlier version, before the rules of today."""
        name = f"{uuid.uuid4().hex}.pdf"
        Path(settings.UPLOAD_DIR, name).write_bytes(make())
        article_id = add_article(client, pdf_url=f"/api/files/{name}")
        fake.requests.clear()
        done = write(client, article_id, "article")
        assert words in done["error"] and "00482913" not in done["error"]
        assert fake.requests == []


class TestWhoMay:
    def test_off_until_set_up(self, client, fellow_client):
        article_id = add_article(client)
        path = f"/api/articles/{article_id}/summaries"
        for who in (client, fellow_client):
            state = who.get(path).json()
            assert (state["on"], state["may_generate"]) == (False, False)
            assert who.post(path, json={"kind": "abstract"}).status_code == 409

    def test_trainees_unless_the_chief_says_no(self, client, fellow_client, use):
        article_id = add_article(client)
        path = f"/api/articles/{article_id}/summaries"
        assert write(fellow_client, article_id)["summary"]
        client.put("/api/settings/ai_trainee_summaries", json={"value": False})
        state = fellow_client.get(path).json()
        assert state["on"] and not state["may_generate"]
        assert state["abstract"]["summary"]["text"] == SUMMARY  # reading stays possible
        assert fellow_client.post(path, json={"kind": "abstract"}).status_code == 403
        assert client.post(path, json={"kind": "abstract"}).status_code == 202
        finished(client, article_id, "abstract")

    def test_only_a_chief_deletes(self, client, fellow_client, use):
        article_id = add_article(client)
        write(client, article_id)
        path = f"/api/articles/{article_id}/summaries/abstract"
        assert fellow_client.delete(path).status_code == 403
        assert client.delete(path).status_code == 200
        assert client.delete(path).status_code == 404

    def test_an_article_needs_its_pdf_here(self, client, use, fake):
        article_id = add_article(client, pdf_url="https://example.org/paper.pdf")
        fake.requests.clear()
        response = client.post(f"/api/articles/{article_id}/summaries", json={"kind": "article"})
        assert response.status_code == 409 and "PDF" in response.json()["detail"]
        assert fake.requests == []

    @pytest.mark.parametrize("path,body,status", [
        ("/api/articles/nope/summaries", {"kind": "abstract"}, 404),
        ("/api/articles/nope/summaries", {"kind": "people"}, 422),
    ])
    def test_bad_requests(self, client, use, path, body, status):
        assert client.post(path, json=body).status_code == status


class TestLimits:
    def test_trainees(self, client, fellow_client, use):
        article_id = add_article(client)
        for _ in range(ai_summaries.trainee_limit.limit):
            write(fellow_client, article_id)
        path = f"/api/articles/{article_id}/summaries"
        assert fellow_client.post(path, json={"kind": "abstract"}).status_code == 429
        write(client, article_id)  # the chief has a limit of their own

    def test_all_trainees_together(self, client, fellow_client, use, monkeypatch):
        monkeypatch.setattr(ai_summaries.all_trainees_limit, "limit", 1)
        article_id = add_article(client)
        write(fellow_client, article_id)
        path = f"/api/articles/{article_id}/summaries"
        assert fellow_client.post(path, json={"kind": "abstract"}).status_code == 429

    def test_a_double_click_and_too_many_at_once(self, client, use, fake):
        articles = [add_article(client) for _ in range(3)]
        use("waiting-model")
        fake.requests.clear()

        def ask(article_id):
            return client.post(f"/api/articles/{article_id}/summaries", json={"kind": "abstract"})

        assert ask(articles[0]).json()["abstract"]["running"]
        assert ask(articles[0]).status_code == ask(articles[1]).status_code == 202
        assert ask(articles[2]).status_code == 503
        fake.release.set()
        for article_id in articles[:2]:
            assert finished(client, article_id, "abstract")["summary"]
        assert len(fake.chats) == 2


class TestTraces:
    def test_deleting_the_article_removes_them(self, client, use, db_session):
        article_id = add_article(client)
        write(client, article_id)
        assert client.delete(f"/api/articles/{article_id}").status_code == 200
        assert db_session.query(ArticleSummary).count() == 0

    def test_deleted_while_it_is_written(self, client, use, fake, db_session):
        article_id = add_article(client)
        use("waiting-model")
        client.post(f"/api/articles/{article_id}/summaries", json={"kind": "abstract"})
        client.delete(f"/api/articles/{article_id}")
        fake.release.set()
        for _ in range(100):
            if not ai_summaries._running:
                break
            time.sleep(0.05)
        assert db_session.query(ArticleSummary).count() == 0

    def test_the_change_log_names_who_but_not_the_text(self, fellow_client, client, use, db_session):
        article_id = add_article(client)
        write(fellow_client, article_id)
        row = db_session.query(AuditLog).filter(AuditLog.entity == "article_summary").one()
        assert (row.action, row.actor_role, row.entity_id) == ("create", "fellow", article_id)
        assert "Early endoscopy" in row.after and "mortality" not in row.after
