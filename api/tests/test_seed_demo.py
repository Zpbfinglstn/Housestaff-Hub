"""The sample data of Demo Mode and ``manage seed-demo``: fictional, on a fresh
database only, and something on every page whatever day it is."""

import json
from datetime import date, timedelta

import pytest

from database import Base
from models import (
    Article,
    ArticleLabel,
    ArticleSummary,
    AutofillRun,
    BackupWeek,
    CallMonth,
    CallShift,
    ConferenceArticle,
    ConferencePresenter,
    ConferenceSeries,
    ConferenceSession,
    DocumentFile,
    Fellow,
    Payback,
    Resource,
    SwapRequest,
    Task,
    TimeOff,
)
from services import ai_summaries, phi_guard, seed_demo, storage

TODAY = date(2026, 9, 8)


@pytest.fixture
def fresh_db(db_session):
    """db_session wipes every table, so it is a fresh database here."""
    yield db_session
    for folder in (storage.library_dir(), storage.documents_dir()):
        for path in folder.iterdir():
            path.unlink()


class TestSeedDemo:
    @pytest.mark.parametrize("today", [
        TODAY, date(2026, 12, 31), date(2027, 1, 1), date(2027, 2, 28), date(2026, 7, 1),
        date(2026, 10, 31), date(2028, 2, 29)], ids=str)
    def test_nothing_is_empty_on_any_day(self, fresh_db, today):
        db = fresh_db
        summary = seed_demo.seed_demo(db, today=today)
        assert all(summary.values()), summary
        assert summary["conferences"] == 4 and summary["sessions"] >= 60
        for model in (ArticleLabel, AutofillRun, BackupWeek, CallMonth, Resource, Task):
            assert db.query(model).count(), model.__name__
        # Everything lands around today.
        days = [day for (day,) in db.query(CallShift.date)]
        assert len(days) > 90
        assert min(days) >= today - timedelta(days=45) and max(days) <= today + timedelta(days=46)
        assert min(day for (day,) in db.query(ConferenceSession.date)) >= today - timedelta(days=60)
        for series in db.query(ConferenceSeries):
            dates = [row.date for row in db.query(ConferenceSession).filter_by(series_id=series.id)]
            assert min(dates) < today < max(dates), series.name
        assert {row.status for row in db.query(TimeOff)} == {"pending", "approved"}
        assert {row.status for row in db.query(Payback)} == {"owed", "repaid"}
        # Requests for the chief to decide, all about shifts trainees can see.
        swaps = db.query(SwapRequest).all()
        assert [row.status for row in swaps] == ["pending"] * 2
        assert {bool(row.to_fellow_id) for row in swaps} == {True, False}
        assert db.query(ConferencePresenter).count() >= 15
        assert db.query(ConferenceArticle).count() >= 4

    def test_the_call_plan_keeps_the_rules(self, fresh_db):
        """Nobody is on call while away, or on the rotation that takes no call."""
        from crud import requests as crud_requests
        from services import call_context

        seed_demo.seed_demo(fresh_db, today=TODAY)
        start, end = TODAY - timedelta(days=45), TODAY + timedelta(days=46)
        # Covers are made by hand afterwards, like in a real program.
        worked = {(row.credit_fellow_id or row.fellow_id, row.date)
                  for row in fresh_db.query(CallShift)}
        assert not worked & crud_requests.approved_unavailable(fresh_db, start, end)
        blocks = call_context.rotation_blocks(fresh_db, start, end)
        assert blocks.exempt and not worked & blocks.exempt

    def test_names_are_obviously_fake(self, fresh_db):
        seed_demo.seed_demo(fresh_db, today=TODAY)
        names = {row.name for row in fresh_db.query(Fellow).all()}
        assert names == {*seed_demo.DEMO_FELLOWS, *seed_demo.DEMO_FACULTY}
        fake = ("Faux", "Mock", "Pretend", "Standin", "Substitute", "Example", "Fictional")
        assert all(name.endswith(fake) for name in names)

    def test_all_demo_text_passes_the_phi_guard(self, fresh_db):
        """Every text in every table, whoever adds one."""
        seed_demo.seed_demo(fresh_db, today=TODAY)
        ids = ("id", "stored_name", "source", "password_hash", "detail", "before", "after", "embedding")
        texts = []
        for table in Base.metadata.sorted_tables:
            columns = [c for c in table.columns
                       if not c.name.endswith(ids) and not c.name.endswith("json")]
            for row in () if not columns else fresh_db.execute(table.select().with_only_columns(*columns)):
                texts += [value for value in row if isinstance(value, str)]
        texts += [value for value in seed_demo.ARTICLE_TEXT]
        assert len(texts) > 500
        phi_guard.check_all(texts, phi_guard.STRICT)

    def test_articles_are_ready_for_concept_search(self, fresh_db):
        from models import Document
        from services.embedding_service import set_embedder
        from test_semantic_search import FakeEmbedder

        set_embedder(FakeEmbedder())
        try:
            seed_demo.seed_demo(fresh_db, today=TODAY)
        finally:
            set_embedder(None)
        embedded = {article_id for (article_id,) in fresh_db.query(Document.article_id)}
        assert embedded == {article_id for (article_id,) in fresh_db.query(Article.id)}

    def test_the_pdf_and_its_summaries(self, fresh_db):
        from services import pdf_worker

        seed_demo.seed_demo(fresh_db, today=TODAY)
        article = fresh_db.query(Article).filter(Article.pdf_url.is_not(None)).one()
        path = storage.library_dir() / article.pdf_url.rpartition("/")[2]
        text, cut = pdf_worker.read_text(path, 10_000)
        assert not cut and article.title in text
        assert "This article is fictional" in text and "if any of this" in text  # to the end
        rows = fresh_db.query(ArticleSummary).all()
        assert {row.kind for row in rows} == set(ai_summaries.KINDS)
        assert all(row.source == ai_summaries.source_of(article, row.kind) for row in rows)
        assert all("no AI was asked" in row.provider for row in rows)

    def test_the_shared_documents_are_there(self, fresh_db):
        from services import document_check

        seed_demo.seed_demo(fresh_db, today=TODAY)
        rows = fresh_db.query(DocumentFile).all()
        assert len(rows) == 5 and {row.status for row in rows} == {"ready"}
        for row in rows:
            path = storage.documents_dir() / row.stored_name
            assert path.stat().st_size == row.size_bytes
            # What the row says about the check is also what it would find.
            assert document_check.check_file(path, row.name.rpartition(".")[2]).status == "clear"

    def test_refuses_when_fellows_exist(self, fresh_db):
        from crud import fellows as crud_fellows

        crud_fellows.create_fellow(fresh_db, "Someone Real")
        with pytest.raises(seed_demo.SeedRefused):
            seed_demo.seed_demo(fresh_db, today=TODAY)
        assert fresh_db.query(Fellow).count() == 1

    @pytest.mark.parametrize("table", ["documents", "articles"])
    def test_refuses_when_there_is_other_data_but_no_people(self, fresh_db, table):
        from models import Article, DocumentFolder

        row = (DocumentFolder(name="Real policies") if table == "documents"
               else Article(title="A real article", abstract="Text."))
        fresh_db.add(row)
        fresh_db.commit()
        with pytest.raises(seed_demo.SeedRefused):
            seed_demo.seed_demo(fresh_db, today=TODAY)
        assert fresh_db.query(Fellow).count() == 0

    def test_rotation_schedule_covers_this_month_and_the_next(self, fresh_db):
        from crud import rotations as crud_rotations

        seed_demo.seed_demo(fresh_db, today=TODAY)
        schedule = crud_rotations.get_current_schedule(fresh_db)
        assert schedule.month_label == "September – October 2026"
        entries = json.loads(schedule.schedule_json)["entries"]
        weekdays = [date(2026, 9, 1) + timedelta(days=n) for n in range(61)]
        weekdays = [day.isoformat() for day in weekdays if day.weekday() < 5]
        assert [entry["date"] for entry in entries] == [
            day for day in weekdays for _ in seed_demo.DEMO_FELLOWS]
