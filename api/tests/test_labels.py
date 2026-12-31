"""Tests for label CRUD and label suggestion endpoints."""
import pytest


@pytest.fixture(autouse=True)
def seed_labels(db_session):
    """Seed the gastroenterology starter set before each test."""
    from crud import labels as crud_labels
    crud_labels.apply_starter_set(db_session, "Gastroenterology")


@pytest.fixture
def sample_label(client, db_session):
    """Create a test label."""
    resp = client.post("/api/labels", json={"name": "Test Label", "color": "#FF0000"})
    assert resp.status_code == 200
    return resp.json()


def test_list_labels_empty(client):
    resp = client.get("/api/labels")
    assert resp.status_code == 200
    # Should include seeded system labels
    data = resp.json()
    assert "labels" in data
    assert len(data["labels"]) > 0


def test_seed_default_labels(client):
    resp = client.get("/api/labels")
    assert resp.status_code == 200
    labels = resp.json()["labels"]
    names = [l["name"] for l in labels]
    assert "IBD - Crohn's Disease" in names
    assert "GI Oncology" in names
    assert "Meta-Analysis / Systematic Review" in names


def test_create_label(client):
    resp = client.post("/api/labels", json={"name": "Neurogastroenterology", "color": "#123456"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Neurogastroenterology"
    assert data["color"] == "#123456"
    assert data["label_type"] == "custom"
    assert "id" in data


def test_create_duplicate_label_is_refused(client):
    """Answering "created" would hide that the chosen colour was dropped."""
    assert client.post("/api/labels", json={"name": "Unique Label"}).status_code == 200

    resp = client.post("/api/labels", json={"name": " unique label ", "color": "#00FF00"})
    assert resp.status_code == 409
    assert "already exists" in resp.json()["detail"]


def test_list_labels_filter_by_type(client):
    resp = client.get("/api/labels?label_type=system")
    assert resp.status_code == 200
    for label in resp.json()["labels"]:
        assert label["label_type"] == "system"


def test_list_labels_search(client, sample_label):
    resp = client.get("/api/labels?search=Test")
    assert resp.status_code == 200
    data = resp.json()["labels"]
    assert any(l["name"] == "Test Label" for l in data)


def test_update_label(client, sample_label):
    label_id = sample_label["id"]
    resp = client.put(f"/api/labels/{label_id}", json={"name": "Renamed Label"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "Renamed Label"


def test_update_system_label_rejected(client):
    resp = client.get("/api/labels?label_type=system")
    sys_label = resp.json()["labels"][0]
    resp = client.put(f"/api/labels/{sys_label['id']}", json={"name": "Hacked"})
    assert resp.status_code == 403


def test_delete_custom_label(client, sample_label):
    label_id = sample_label["id"]
    resp = client.delete(f"/api/labels/{label_id}")
    assert resp.status_code == 200
    
    resp = client.get(f"/api/labels?search={sample_label['name']}")
    assert not any(l["id"] == label_id for l in resp.json()["labels"])


def _labels(client):
    return {label["name"]: label["id"] for label in client.get("/api/labels").json()["labels"]}


def _deleted_in_the_log(client):
    entries = client.get("/api/audit?entity=label").json()["entries"]
    return [entry for entry in entries if entry["entity"] == "label" and entry["action"] == "delete"]


def test_chief_deletes_a_starter_label(client, db_session):
    """It comes off the articles, the articles stay, and it is in the change log."""
    from crud import articles as crud_articles, labels as crud_labels

    article = crud_articles.create_article(db_session, title="T", abstract="A", status="in_pool")
    ids = _labels(client)
    for name in ("Hepatology", "Motility"):
        crud_labels.add_label_to_article(db_session, article.id, ids[name])
    assert client.delete(f"/api/labels/{ids['Hepatology']}").status_code == 200
    assert "Hepatology" not in _labels(client)
    kept = client.get(f"/api/articles/{article.id}").json()
    assert [label["name"] for label in kept["labels"]] == ["Motility"]
    [entry] = _deleted_in_the_log(client)
    assert entry["entity_id"] == ids["Hepatology"]
    assert "Hepatology" in str(entry["before"])
    assert entry["actor_role"] == "chief"


def test_chief_deletes_many_labels(client, sample_label):
    ids = _labels(client)
    chosen = [ids["Hepatology"], ids["Required"], sample_label["id"]]
    response = client.post("/api/labels/bulk-delete",
                           json={"label_ids": [*chosen, chosen[0], "gone-already"]})
    assert response.status_code == 200
    assert response.json() == {"deleted": 3, "missing": 1}
    assert set(_labels(client)) == set(ids) - {"Hepatology", "Required", sample_label["name"]}
    assert {entry["entity_id"] for entry in _deleted_in_the_log(client)} == set(chosen)


def test_every_label_can_go(client):
    everything = list(_labels(client).values())
    assert client.post("/api/labels/bulk-delete", json={"label_ids": everything}).status_code == 200
    assert _labels(client) == {}


@pytest.mark.parametrize("ids", [[], ["x"] * 201, ["x" * 37], "all", None, [None]])
def test_bulk_delete_is_bounded(client, ids):
    before = _labels(client)
    assert client.post("/api/labels/bulk-delete", json={"label_ids": ids}).status_code == 422
    assert _labels(client) == before


def test_fellow_cannot_delete_labels(client, fellow_client):
    before = _labels(client)
    one = before["Hepatology"]
    assert fellow_client.delete(f"/api/labels/{one}").status_code == 403
    assert fellow_client.post("/api/labels/bulk-delete", json={"label_ids": [one]}).status_code == 403
    assert _labels(client) == before


def test_deleted_labels_stay_away_after_a_restart(client):
    from services.startup import run_startup

    ids = _labels(client)
    client.post("/api/labels/bulk-delete", json={"label_ids": [ids["Hepatology"], ids["Guidelines"]]})
    left = _labels(client)
    run_startup()
    assert _labels(client) == left
    assert "Guidelines" not in left


def test_a_deleted_label_comes_back_only_when_its_set_is_added_again(client):
    client.delete(f"/api/labels/{_labels(client)['Hepatology']}")
    body = client.post("/api/labels/starter-set", json={"set_name": "Gastroenterology"}).json()
    assert body["added"] == ["Hepatology"]


def test_a_label_of_ones_own_is_not_doubled_by_a_set(client):
    assert client.post("/api/labels", json={"name": "cardiology"}).status_code == 200
    body = client.post("/api/labels/starter-set", json={"set_name": "Internal Medicine"}).json()
    assert "Cardiology" in body["skipped"]
    assert "Cardiology" not in _labels(client)


def test_delete_nonexistent_label(client):
    resp = client.delete("/api/labels/nonexistent-id")
    assert resp.status_code == 404


def test_label_suggestions(client, sample_label):
    resp = client.get("/api/labels/suggestions?q=Test")
    assert resp.status_code == 200
    results = resp.json()
    assert any(r["name"] == "Test Label" for r in results)


def test_label_suggestions_no_match(client):
    resp = client.get("/api/labels/suggestions?q=xyznonexistent")
    assert resp.status_code == 200
    assert resp.json() == []


def test_label_article_count(client, db_session):
    from models import Article
    from crud import articles as crud_articles, labels as crud_labels
    
    article = crud_articles.create_article(
        db_session, title="Test Article", abstract="Test abstract", status="in_pool"
    )
    label_resp = client.post("/api/labels", json={"name": "CountTest"})
    label_id = label_resp.json()["id"]
    
    crud_labels.add_label_to_article(db_session, article.id, label_id, source="manual")
    
    resp = client.get("/api/labels?search=CountTest")
    label = resp.json()["labels"][0]
    assert label["article_count"] == 1


# ── Starter sets ──────────────────────────────────────

def test_apply_starter_set_adds_missing(client):
    resp = client.post("/api/labels/starter-set", json={"set_name": "Internal Medicine"})
    assert resp.status_code == 200
    body = resp.json()
    assert "Cardiology" in body["added"]
    assert "IBD - Crohn's Disease" not in body["added"]  # already there, not in this set
    names = {label["name"] for label in client.get("/api/labels").json()["labels"]}
    assert "IBD - Crohn's Disease" in names  # applying another set never removes


def test_apply_starter_set_never_deletes(client):
    """The chief may switch sets later; nothing already on the install goes."""
    before = {l["name"] for l in client.get("/api/labels").json()["labels"]}
    resp = client.post("/api/labels/starter-set", json={"set_name": "Internal Medicine"})
    assert resp.status_code == 200
    after = {l["name"] for l in client.get("/api/labels").json()["labels"]}
    assert before <= after


def test_apply_starter_set_is_idempotent(client):
    first = client.post("/api/labels/starter-set", json={"set_name": "Gastroenterology"})
    assert first.json()["added"] == []
    assert set(first.json()["skipped"]) >= {"Guidelines", "Required"}


def test_apply_starter_set_none_adds_nothing(client):
    resp = client.post("/api/labels/starter-set", json={"set_name": "none"})
    assert resp.status_code == 200
    assert resp.json() == {"added": [], "skipped": []}


def test_apply_unknown_starter_set_is_refused(client):
    resp = client.post("/api/labels/starter-set", json={"set_name": "pediatrics"})
    assert resp.status_code == 422


def test_starter_set_requires_a_name(client):
    assert client.post("/api/labels/starter-set", json={}).status_code == 422


def test_fellow_cannot_apply_a_starter_set(fellow_client):
    resp = fellow_client.post("/api/labels/starter-set", json={"set_name": "none"})
    assert resp.status_code == 403
