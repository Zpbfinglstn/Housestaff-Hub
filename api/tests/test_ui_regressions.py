"""Server defects found by using the app in a browser, and the rules around their fixes."""

from datetime import date

import pytest

from helpers import add_presentation
from models import Article
from services.rotation_parser import parse_rotation_csv


def _assign(client, name, day, **extra):
    return client.post("/api/schedule", json={"fellow_name": name, "date": day, **extra})


def _schedule(client):
    return client.get("/api/schedule?year=2026").json()["presentations"]


class TestPresentations:
    def test_article_can_be_chosen_later(self, client, db_session):
        made = _assign(client, "Ada", "2026-09-01")
        assert made.status_code == 201
        assert made.json()["article_id"] is None

        article = Article(title="Chosen later", abstract="Abstract", status="in_pool")
        db_session.add(article)
        db_session.commit()
        url = f"/api/schedule/{made.json()['id']}"
        assert client.put(url, json={"article_id": str(article.id)}).status_code == 200
        assert _schedule(client)[0]["article_title"] == "Chosen later"

        # Leaving the article out keeps it; an explicit null takes it off again.
        assert client.put(url, json={"date": "2026-09-08"}).status_code == 200
        assert _schedule(client)[0]["article_id"]
        assert client.put(url, json={"article_id": None}).status_code == 200
        assert _schedule(client)[0]["article_id"] is None

    def test_unknown_article_is_404_not_a_crash(self, client):
        assert _assign(client, "Ada", "2026-09-01", article_id="nope").status_code == 404
        made = _assign(client, "Ada", "2026-09-01").json()
        response = client.put(f"/api/schedule/{made['id']}", json={"article_id": "nope"})
        assert response.status_code == 404

    def test_chief_removes_a_presentation(self, client):
        url = f"/api/schedule/{_assign(client, 'Ada', '2026-09-01').json()['id']}"
        assert client.delete(url).status_code == 200
        assert _schedule(client) == []
        assert client.delete(url).status_code == 404

    def test_fellow_cannot_remove_a_presentation(self, fellow_client, db_session):
        row = add_presentation(db_session, "Ada", date(2026, 9, 1))
        assert fellow_client.delete(f"/api/schedule/{row.id}").status_code == 403


class TestRenamingAPerson:
    def test_presentations_follow_the_new_name(self, client):
        """The old form sends a name; the session keeps the person."""
        ada = client.post("/api/fellows", json={"name": "Ada Old"}).json()
        _assign(client, "Ada Old", "2026-09-01")
        _assign(client, "Somebody Else", "2026-09-08")

        response = client.put(f"/api/fellows/{ada['id']}", json={"name": "Ada New"})
        assert response.status_code == 200

        assert [row["fellow_name"] for row in _schedule(client)] == ["Ada New", "Somebody Else"]
        tally = client.get("/api/events/presenter-tally?start=2026-07-01&end=2027-06-30").json()
        assert [(f["name"], f["presentations"]) for f in tally["fellows"]] == [("Ada New", 1)]

    def test_a_leftover_booking_under_the_new_name_is_no_obstacle(self, client):
        """Presenters are people now, so two of the same name do not get mixed up."""
        _assign(client, "Bo", "2026-09-01")  # left behind by someone deleted
        ada = client.post("/api/fellows", json={"name": "Ada"}).json()
        _assign(client, "Ada", "2026-09-01")
        _assign(client, "Ada", "2026-09-08")

        assert client.put(f"/api/fellows/{ada['id']}", json={"name": "Bo"}).status_code == 200
        assert [row["fellow_name"] for row in _schedule(client)] == ["Bo", "Bo", "Bo"]
        tally = client.get("/api/events/presenter-tally?start=2026-07-01&end=2027-06-30").json()
        assert [(f["name"], f["presentations"]) for f in tally["fellows"]] == [("Bo", 2)]


class TestLabelNames:
    def test_rename_onto_an_existing_label_is_refused(self, client):
        client.post("/api/labels", json={"name": "Taken"})
        other = client.post("/api/labels", json={"name": "Other"}).json()
        url = f"/api/labels/{other['id']}"
        assert client.put(url, json={"name": "Taken"}).status_code == 409
        # Changing only the case or colour of the label itself is fine.
        response = client.put(url, json={"name": "OTHER", "color": "#00FF00"})
        assert response.status_code == 200
        assert response.json()["name"] == "OTHER"


class TestEditingAnArticle:
    def _article(self, client, **extra):
        body = {"title": "T", "abstract": "A", "doi": "10.1/x", **extra}
        return client.put("/api/articles/new", json=body).json()["id"]

    def test_null_clears_doi_and_link_but_not_required_fields(self, client):
        url = f"/api/articles/{self._article(client, pdf_url='https://example.org/a.pdf')}"
        assert client.put(url, json={"is_required": True}).status_code == 200
        assert client.get(url).json()["doi"] == "10.1/x"  # left out: kept

        body = {"doi": None, "pdf_url": None, "title": None}
        assert client.put(url, json=body).status_code == 200
        article = client.get(url).json()
        assert (article["doi"], article["pdf_url"], article["title"]) == (None, None, "T")

    def test_unknown_label_is_refused_before_anything_is_written(self, client):
        url = f"/api/articles/{self._article(client)}"
        response = client.put(url, json={"title": "New", "label_ids": ["nope"]})
        assert response.status_code == 404
        assert client.get(url).json()["title"] == "T"

    def test_article_with_two_chosen_labels_is_counted_once(self, client):
        ids = [client.post("/api/labels", json={"name": f"Topic {i}"}).json()["id"] for i in (1, 2)]
        self._article(client, label_ids=ids)
        listing = client.get(f"/api/articles?label_ids={','.join(ids)}").json()
        assert listing["total"] == len(listing["articles"]) == 1


class TestRotationHeaders:
    @pytest.mark.parametrize("tuesday, thursday, september", [
        ("Tue", "Thu", "Sep"),
        ("Tues.", "Thur", "Sept."),
        ("TUESDAY", "Thursday,", "September"),
        ("Tues", "Thurs", "Sept"),
    ])
    def test_common_spellings_are_accepted(self, tuesday, thursday, september):
        thursday = f'"{thursday} {september} 3"'
        text = (
            f",Mon Aug 31,{tuesday} {september} 1,Wed {september} 2,{thursday}\n"
            "Ada (Liver),A,B,C,D\n"
        )
        result = parse_rotation_csv(text, today=date(2026, 9, 7))
        assert [entry["date"] for entry in result["entries"]] == [
            "2026-08-31", "2026-09-01", "2026-09-02", "2026-09-03",
        ]

    def test_not_a_weekday_is_still_refused(self):
        with pytest.raises(ValueError, match="No rotation schedule found"):
            parse_rotation_csv(",Moon Aug 31\nAda,Clinic\n", today=date(2026, 9, 7))
