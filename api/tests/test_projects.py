"""Tests for the research-projects Kanban board endpoints and the people role model."""
import pytest


# ── Fixtures ──────────────────────────────────────────
@pytest.fixture
def people(client):
    """Create a fellow, a resident, and an attending; return their IDs."""
    a = client.post("/api/fellows", json={"name": "Fellow A", "role": "fellow"}).json()
    r = client.post("/api/fellows", json={"name": "Resident R", "role": "resident"}).json()
    t = client.post("/api/fellows", json={"name": "Attending T", "role": "attending"}).json()
    return {"fellow": a, "resident": r, "attending": t}


@pytest.fixture
def project(client, people):
    """A case-report project with two authors and two tasks."""
    resp = client.post(
        "/api/projects",
        json={
            "title": "Colonoscopy Complications",
            "description": "Retrospective review of adverse events",
            "project_type": "case_report",
            "stage": "data_collection",
            "irb_status": "exempt",
            "irb_reference": "EX-2024-11",
            "fellow_ids": [people["fellow"]["id"], people["attending"]["id"]],
            "tasks": [
                {"title": "Query the database", "status": "done"},
                {"title": "Abstract data", "status": "todo", "due_date": "2026-12-01"},
            ],
        },
    )
    assert resp.status_code == 201
    return resp.json()


# ── People / role ─────────────────────────────────────
class TestPeopleRole:
    def test_fellows_list_includes_role(self, client, people):
        data = client.get("/api/fellows").json()
        by_name = {f["name"]: f for f in data["fellows"]}
        assert by_name["Resident R"]["role"] == "resident"
        assert by_name["Attending T"]["role"] == "attending"
        assert by_name["Fellow A"]["role"] == "fellow"

    def test_fellows_filter_by_role(self, client, people):
        data = client.get("/api/fellows", params={"role": "attending"}).json()
        assert [f["name"] for f in data["fellows"]] == ["Attending T"]

    def test_create_person_with_default_role(self, client):
        resp = client.post("/api/fellows", json={"name": "New Person"})
        assert resp.status_code == 201
        assert resp.json()["role"] == "fellow"

    def test_invalid_role_rejected(self, client):
        resp = client.post("/api/fellows", json={"name": "Bad", "role": "nurse"})
        assert resp.status_code == 422

    def test_get_fellow_names_filters_to_fellows(self, client, db_session):
        """The calendar presenter list contains only ``fellow``-role people."""
        from models import Fellow

        db_session.add(Fellow(name="Fellow A", role="fellow"))
        db_session.add(Fellow(name="Resident R", role="resident"))
        db_session.add(Fellow(name="Attending T", role="attending"))
        db_session.commit()

        names = client.get("/api/auth/verify").json()["fellow_options"]
        assert "Fellow A" in names
        assert "Resident R" not in names
        assert "Attending T" not in names


# ── Project CRUD ──────────────────────────────────────
class TestProjectCrud:
    def test_create_with_authors_and_tasks(self, client, people, project):
        assert project["project_type"] == "case_report"
        assert project["stage"] == "data_collection"
        assert project["irb_status"] == "exempt"
        assert project["irb_reference"] == "EX-2024-11"
        assert project["task_total"] == 2
        assert project["task_done"] == 1
        names = {c["name"] for c in project["contributors"]}
        assert names == {"Fellow A", "Attending T"}

    def test_detail_returns_tasks_and_authors(self, client, project):
        data = client.get(f"/api/projects/{project['id']}").json()
        assert len(data["tasks"]) == 2
        assert {t["title"] for t in data["tasks"]} == {"Query the database", "Abstract data"}
        assert any(t["due_date"] == "2026-12-01" for t in data["tasks"])
        assert len(data["contributors"]) == 2

    def test_list_empty(self, client):
        data = client.get("/api/projects").json()
        assert data["total"] == 0
        assert data["projects"] == []

    def test_get_unknown_project_404(self, client):
        assert client.get("/api/projects/does-not-exist").status_code == 404

    def test_invalid_project_type_rejected(self, client):
        resp = client.post("/api/projects", json={"title": "X", "project_type": "bogus"})
        assert resp.status_code == 422

    def test_invalid_stage_rejected(self, client):
        resp = client.post("/api/projects", json={"title": "X", "stage": "bogus"})
        assert resp.status_code == 422

    def test_invalid_irb_status_rejected(self, client):
        resp = client.post(
            "/api/projects", json={"title": "X", "irb_status": "weird"}
        )
        assert resp.status_code == 422

    def test_unknown_contributor_rejected(self, client):
        resp = client.post(
            "/api/projects", json={"title": "X", "fellow_ids": ["no-such-id"]}
        )
        assert resp.status_code == 404

    def test_update_fields(self, client, project):
        resp = client.put(
            f"/api/projects/{project['id']}",
            json={
                "title": "Renamed",
                "project_type": "retrospective_study",
                "irb_status": "approved",
                "irb_reference": "IRB-999",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["title"] == "Renamed"
        assert data["project_type"] == "retrospective_study"
        assert data["irb_status"] == "approved"
        # Untouched fields persist
        assert data["irb_reference"] == "IRB-999"
        assert data["stage"] == "data_collection"

    def test_update_clears_irb_fields(self, client, project):
        resp = client.put(
            f"/api/projects/{project['id']}",
            json={"irb_status": None, "irb_reference": None, "irb_expiry": None},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["irb_status"] is None
        assert data["irb_reference"] is None
        assert data["irb_expiry"] is None

    def test_move_stage(self, client, project):
        resp = client.post(
            f"/api/projects/{project['id']}/move", json={"stage": "writing"}
        )
        assert resp.status_code == 200
        assert resp.json()["stage"] == "writing"

    def test_move_to_invalid_stage_rejected(self, client, project):
        resp = client.post(
            f"/api/projects/{project['id']}/move", json={"stage": "nonsense"}
        )
        assert resp.status_code == 422

    def test_set_contributors_replaces_set(self, client, people, project):
        only_resident = [people["resident"]["id"]]
        resp = client.put(
            f"/api/projects/{project['id']}/contributors",
            json={"fellow_ids": only_resident},
        )
        assert resp.status_code == 200
        names = {c["name"] for c in resp.json()["contributors"]}
        assert names == {"Resident R"}

    def test_set_contributors_unknown_rejected(self, client, project):
        resp = client.put(
            f"/api/projects/{project['id']}/contributors",
            json={"fellow_ids": ["ghost"]},
        )
        assert resp.status_code == 404

    def test_delete_cascades(self, client, project):
        # Capture task id from the detail view
        detail = client.get(f"/api/projects/{project['id']}").json()
        task_id = detail["tasks"][0]["id"]
        resp = client.delete(f"/api/projects/{project['id']}")
        assert resp.status_code == 200
        assert client.get(f"/api/projects/{project['id']}").status_code == 404
        # Orphaned task id should 404 against the (gone) project
        assert client.delete(f"/api/projects/{project['id']}/tasks/{task_id}").status_code == 404


# ── Filters ───────────────────────────────────────────
class TestProjectFilters:
    def _seed(self, client, people):
        client.post("/api/projects", json={
            "title": "QI: Reduced Length of Stay", "project_type": "qi",
            "stage": "approvals", "fellow_ids": [people["fellow"]["id"]],
        })
        client.post("/api/projects", json={
            "title": "Colon Cancer Screening Study", "project_type": "retrospective_study",
            "stage": "analysis", "fellow_ids": [people["resident"]["id"]],
        })
        client.post("/api/projects", json={
            "title": "Odd Case of Gastric Mass", "project_type": "case_report",
            "stage": "writing", "fellow_ids": [people["attending"]["id"]],
        })

    def test_filter_by_project_type(self, client, people):
        self._seed(client, people)
        data = client.get("/api/projects", params={"project_type": "qi"}).json()
        assert data["total"] == 1
        assert data["projects"][0]["project_type"] == "qi"

    def test_filter_by_contributor(self, client, people):
        self._seed(client, people)
        data = client.get(
            "/api/projects", params={"contributor_id": people["resident"]["id"]}
        ).json()
        assert data["total"] == 1
        assert data["projects"][0]["title"] == "Colon Cancer Screening Study"

    def test_filter_by_search(self, client, people):
        self._seed(client, people)
        data = client.get("/api/projects", params={"search": "gastric"}).json()
        assert data["total"] == 1
        assert data["projects"][0]["title"] == "Odd Case of Gastric Mass"

    def test_filter_by_stage(self, client, people):
        self._seed(client, people)
        data = client.get("/api/projects", params={"stage": "writing"}).json()
        assert data["total"] == 1


# ── Tasks ─────────────────────────────────────────────
class TestTasks:
    def test_list_tasks(self, client, project):
        data = client.get(f"/api/projects/{project['id']}/tasks").json()
        assert len(data) == 2
        # Ordered by sort_order
        assert data[0]["title"] == "Query the database"

    def test_create_task(self, client, project):
        resp = client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "Statistical analysis", "due_date": "2027-01-15"},
        )
        assert resp.status_code == 201
        assert resp.json()["title"] == "Statistical analysis"
        detail = client.get(f"/api/projects/{project['id']}").json()
        assert detail["task_total"] == 3

    def test_update_task_status(self, client, project):
        detail = client.get(f"/api/projects/{project['id']}").json()
        todo_task = next(t for t in detail["tasks"] if t["status"] == "todo")
        resp = client.put(
            f"/api/projects/{project['id']}/tasks/{todo_task['id']}",
            json={"status": "doing"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "doing"

    def test_cycle_task_to_done_updates_progress(self, client, project):
        detail = client.get(f"/api/projects/{project['id']}").json()
        todo_task = next(t for t in detail["tasks"] if t["status"] == "todo")
        client.put(
            f"/api/projects/{project['id']}/tasks/{todo_task['id']}",
            json={"status": "done"},
        )
        card = client.get(f"/api/projects/{project['id']}").json()
        assert card["task_done"] == 2
        assert card["task_total"] == 2

    def test_update_task_due_date_clear(self, client, project):
        detail = client.get(f"/api/projects/{project['id']}").json()
        task = next(t for t in detail["tasks"] if t["due_date"])
        resp = client.put(
            f"/api/projects/{project['id']}/tasks/{task['id']}",
            json={"due_date": None},
        )
        assert resp.status_code == 200
        assert resp.json()["due_date"] is None

    def test_invalid_task_status_rejected(self, client, project):
        resp = client.post(
            f"/api/projects/{project['id']}/tasks",
            json={"title": "X", "status": "blocked"},
        )
        assert resp.status_code == 422

    def test_delete_task(self, client, project):
        detail = client.get(f"/api/projects/{project['id']}").json()
        task_id = detail["tasks"][0]["id"]
        assert client.delete(f"/api/projects/{project['id']}/tasks/{task_id}").status_code == 200
        remaining = client.get(f"/api/projects/{project['id']}/tasks").json()
        assert all(t["id"] != task_id for t in remaining)

    def test_reorder_tasks(self, client, project):
        detail = client.get(f"/api/projects/{project['id']}").json()
        ids = [t["id"] for t in detail["tasks"]]
        reversed_ids = list(reversed(ids))
        resp = client.put(
            f"/api/projects/{project['id']}/tasks/order",
            json={"task_ids": reversed_ids},
        )
        assert resp.status_code == 200
        ordered = [t["id"] for t in resp.json()]
        assert ordered == reversed_ids

    def test_reorder_unknown_task_rejected(self, client, project):
        resp = client.put(
            f"/api/projects/{project['id']}/tasks/order",
            json={"task_ids": ["nope", "nope2"]},
        )
        assert resp.status_code == 404

    def test_task_on_unknown_project_404(self, client):
        assert client.get("/api/projects/ghost/tasks").status_code == 404