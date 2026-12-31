"""Deny-by-default access policy, response headers, body cap and SPA serving."""

import io

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from helpers import BASE_URL, CSRF, all_routes, concrete_path, make_pdf
from main import app, create_app
from services import access_policy, auth_service

EXPECTED_PUBLIC = {
    ("GET", "/health"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
    # First-run setup: see test_setup.py for what limits it.
    ("GET", "/api/auth/setup"),
    ("POST", "/api/auth/setup"),
    # Own logins: which kinds exist, and one-time codes. See test_accounts.py.
    ("GET", "/api/auth/methods"),
    # A fixed list from the data files, for the setup page. See test_specialty_sets.py.
    ("GET", "/api/labels/starter-sets"),
    ("POST", "/api/auth/invite/check"),
    ("POST", "/api/auth/invite/accept"),
    # The calendar feed is public by design; a bad token is a 404, not a 401.
    ("GET", "/api/feed/{token}.ics"),
}

EXPECTED_FELLOW_WRITES = {
    ("POST", "/api/auth/password"),  # their own only
    ("PUT", "/api/articles/{article_id}"),
    ("POST", "/api/articles/upload"),
    ("POST", "/api/articles/{article_id}/labels"),
    ("DELETE", "/api/articles/{article_id}/labels/{label_id}"),
    ("POST", "/api/articles/{article_id}/summaries"),  # limits: test_ai_summaries.py
    # Field by field, see TestTrainees in test_conferences.py.
    ("POST", "/api/conferences/sessions"),
    ("PUT", "/api/conferences/sessions/{session_id}"),
    ("POST", "/api/schedule"),
    ("PUT", "/api/schedule/{presentation_id}"),
    ("POST", "/api/projects"),
    ("PUT", "/api/projects/{project_id}"),
    ("DELETE", "/api/projects/{project_id}"),
    ("PUT", "/api/projects/{project_id}/contributors"),
    ("POST", "/api/projects/{project_id}/move"),
    ("POST", "/api/projects/{project_id}/tasks"),
    ("PUT", "/api/projects/{project_id}/tasks/order"),
    ("PUT", "/api/projects/{project_id}/tasks/{task_id}"),
    ("DELETE", "/api/projects/{project_id}/tasks/{task_id}"),
    # Time-off and swap requests: create and cancel only.
    ("POST", "/api/time-off"),
    ("POST", "/api/time-off/{request_id}/cancel"),
    ("POST", "/api/swaps"),
    ("POST", "/api/swaps/{request_id}/cancel"),
    ("POST", "/api/call/preferences"),
    ("DELETE", "/api/call/preferences/{preference_id}"),
    ("POST", "/api/documents/files"),  # while switched on: test_trainee_uploads.py
}
# Closed until a chief switches them on.
EXPECTED_SWITCHES = {("POST", "/api/documents/files"): "trainee_document_uploads"}

ROUTES = all_routes(app)
PROTECTED = [r for r in ROUTES if r not in EXPECTED_PUBLIC]
FELLOW_FORBIDDEN = [
    (m, p) for m, p in PROTECTED if m != "GET" and (m, p) not in EXPECTED_FELLOW_WRITES
]


def _ids(route):
    return " ".join(route)


class TestEveryRoute:
    def test_enumeration_sees_the_whole_api(self):
        """Guards the parametrised tests below against silently covering nothing."""
        assert len(ROUTES) >= 45
        prefixes = {p.split("/")[2] for _, p in ROUTES if p.startswith("/api/")}
        assert prefixes == {
            "auth", "articles", "schedule", "search", "files", "fellows", "labels",
            "settings", "rotations", "projects", "call", "time-off", "swaps", "audit",
            "events", "announcements", "resources", "dashboard", "feed", "conferences",
            "accounts", "documents", "demo",
        }

    @pytest.mark.parametrize("route", PROTECTED, ids=_ids)
    def test_anonymous_gets_401(self, anon_client, route):
        method, path = route
        response = anon_client.request(method, concrete_path(path))
        assert response.status_code == 401
        assert response.json() == {"detail": "Not authenticated"}

    @pytest.mark.parametrize("route", FELLOW_FORBIDDEN, ids=_ids)
    def test_fellow_gets_403_on_chief_writes(self, fellow_client, route):
        method, path = route
        assert fellow_client.request(method, concrete_path(path)).status_code == 403

    @pytest.mark.parametrize("route", sorted(EXPECTED_FELLOW_WRITES), ids=_ids)
    def test_fellow_passes_policy_on_allowlisted_writes(self, client, fellow_client, route):
        method, path = route
        if route in EXPECTED_SWITCHES:
            url = f"/api/settings/{EXPECTED_SWITCHES[route]}"
            assert client.put(url, json={"value": True}).status_code == 200
        response = fellow_client.request(method, concrete_path(path), json={})
        assert response.status_code not in (401, 403)

    @pytest.mark.parametrize("route", sorted(EXPECTED_SWITCHES), ids=_ids)
    def test_a_switched_write_is_closed_until_a_chief_opens_it(self, client, fellow_client, route):
        method, path = route
        url = f"/api/settings/{EXPECTED_SWITCHES[route]}"

        def refused():
            return fellow_client.request(method, concrete_path(path), json={}).status_code == 403

        assert refused()
        assert fellow_client.put(url, json={"value": True}).status_code == 403
        assert refused()
        client.put(url, json={"value": True})
        assert not refused()
        client.put(url, json={"value": False})
        assert refused()

    @pytest.mark.parametrize(
        "route",
        [r for r in PROTECTED if r[0] != "GET"]
        + sorted(r for r in EXPECTED_PUBLIC if r[0] != "GET"),
        ids=_ids,
    )
    def test_writes_need_the_csrf_header(self, client, route):
        method, path = route
        for value in (None, "XMLHttpRequest"):
            headers = {"X-Requested-With": value} if value else {}
            bare = TestClient(app, base_url=BASE_URL, headers=headers)
            bare.cookies.set("session", client.cookies["session"])
            response = bare.request(method, concrete_path(path))
            assert response.status_code == 403
            assert "X-Requested-With" in response.json()["detail"]

    @pytest.mark.parametrize("path", [
        "/api/settings", "/api/settings/program_name", "/api/settings/ai", "/api/audit",
        "/api/accounts"])
    def test_chief_only_reads(self, client, fellow_client, path):
        assert client.get(path).status_code == 200
        assert fellow_client.get(path).status_code == 403

    def test_fellow_can_read_everything_else(self, fellow_client):
        for path in ("/api/articles", "/api/fellows", "/api/labels", "/api/projects",
                     "/api/rotations", "/api/schedule?year=2026", "/api/search?q=x"):
            assert fellow_client.get(path).status_code == 200, path

    def test_health_is_public(self, anon_client):
        assert anon_client.get("/health").json() == {"status": "ok"}

    def test_feed_route_is_public(self, anon_client, db_session):
        """The one new public route: no session needed, bad token is a 404."""
        from services import feed as feed_service

        response = anon_client.get("/api/feed/deadbeefdeadbeef.ics")
        assert response.status_code == 404
        # With a real token the same anonymous request is served.
        token = feed_service.new_token()
        feed_service.store_token(db_session, token)
        served = anon_client.get(f"/api/feed/{token}.ics")
        assert served.status_code == 200
        assert served.headers["content-type"].startswith("text/calendar")


class TestPolicyTables:
    def test_lists_are_exactly_as_reviewed(self):
        served = set(ROUTES)
        assert access_policy.PUBLIC_ROUTES - {("GET", access_policy.SPA_ROUTE)} == EXPECTED_PUBLIC
        assert access_policy.FELLOW_WRITE_ROUTES == EXPECTED_FELLOW_WRITES
        assert access_policy.FELLOW_WRITE_SETTINGS == EXPECTED_SWITCHES
        assert set(EXPECTED_SWITCHES) <= EXPECTED_FELLOW_WRITES
        # A renamed route must not leave a dangling entry behind.
        assert access_policy.FELLOW_WRITE_ROUTES <= served

    def test_new_router_is_protected_until_allowlisted(self, client, fellow_client, monkeypatch):
        router = APIRouter()

        @router.get("/{thing_id}")
        def read(thing_id: str):
            return {"ok": True}

        @router.post("")
        def write():
            return {"ok": True}

        fresh = create_app()
        fresh.include_router(router, prefix="/api/things")

        @fresh.get("/not-under-api")
        def stray():
            return {"ok": True}

        def as_(source):
            c = TestClient(fresh, base_url=BASE_URL, headers=CSRF)
            if source:
                c.cookies.set("session", source.cookies["session"])
            return c

        anon, fellow, chief = as_(None), as_(fellow_client), as_(client)
        assert anon.get("/api/things/1").status_code == 401
        assert anon.post("/api/things").status_code == 401
        assert anon.get("/not-under-api").status_code == 401
        assert fellow.get("/api/things/1").status_code == 200
        assert fellow.post("/api/things").status_code == 403
        assert chief.post("/api/things").status_code == 200

        monkeypatch.setattr(
            access_policy, "FELLOW_WRITE_ROUTES",
            access_policy.FELLOW_WRITE_ROUTES | {("POST", "/api/things")},
        )
        assert fellow.post("/api/things").status_code == 200

    @pytest.mark.parametrize("path", ["/api", "/api/", "/api/nope", "/api/articles/"])
    def test_unknown_api_paths_need_a_session(self, anon_client, path):
        assert anon_client.get(path, follow_redirects=False).status_code == 401

    def test_backstop_rejects_when_the_middleware_did_not_run(self, monkeypatch):
        """An app wired without the policy middleware must fail closed."""
        unguarded = create_app()
        unguarded.user_middleware.clear()
        c = TestClient(unguarded, base_url=BASE_URL, headers=CSRF)
        assert c.get("/api/articles").status_code == 403

    def test_websockets_are_refused(self, anon_client):
        from starlette.websockets import WebSocketDisconnect

        with pytest.raises(WebSocketDisconnect):
            with anon_client.websocket_connect("/api/articles"):
                pass

    def test_fellow_cannot_create_labels_through_an_article(self, fellow_client, client):
        import uuid

        body = {"title": "T", "abstract": "A", "label_names": ["Smuggled label"]}
        target = f"/api/articles/{uuid.uuid4()}"
        assert fellow_client.put(target, json=body).status_code == 403
        assert fellow_client.get(target).status_code == 404  # nothing half-written
        assert client.put(target, json=body).status_code == 200
        assert fellow_client.put(target, json=body).status_code == 200  # label exists now


class TestHeaders:
    @pytest.mark.parametrize("path", ["/health", "/api/articles", "/nope"])
    def test_security_headers_everywhere(self, anon_client, path):
        headers = anon_client.get(path).headers
        assert headers["content-security-policy"] == (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'none'"
        )
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "no-referrer"
        assert "camera=()" in headers["permissions-policy"]
        assert headers["strict-transport-security"].startswith("max-age=")
        assert (headers.get("cache-control") == "no-store") == path.startswith("/api")

    def test_no_cors(self, client):
        origin = {"Origin": "https://evil.example"}
        response = client.get("/api/articles", headers=origin)
        assert not [h for h in response.headers if h.startswith("access-control-")]
        preflight = client.options(
            "/api/articles", headers={**origin, "Access-Control-Request-Method": "POST"}
        )
        assert not [h for h in preflight.headers if h.startswith("access-control-")]

    def test_docs_only_in_development(self, monkeypatch, db_session):
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert TestClient(create_app(), base_url=BASE_URL).get(path).status_code == 404
        monkeypatch.setattr(access_policy.settings, "APP_ENV", "development")
        dev = TestClient(create_app(), base_url=BASE_URL)
        assert dev.get("/openapi.json").status_code == 200
        assert dev.get("/docs").status_code == 200
        assert dev.get("/api/articles").status_code == 401

    def test_internal_errors_are_generic(self, client, db_session, monkeypatch):
        from crud import articles as crud_articles

        def boom(*args, **kwargs):
            raise RuntimeError("secret internal detail")

        monkeypatch.setattr(crud_articles, "list_articles", boom)
        response = client.get("/api/articles")
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal server error"}
        assert response.headers["x-frame-options"] == "DENY"


class TestBodyCap:
    def test_declared_length(self, client):
        response = client.post(
            "/api/articles/upload", content=b"", headers={"Content-Length": str(40 * 1024 * 1024)}
        )
        assert response.status_code == 413

    @staticmethod
    def _stream(prefix: bytes, chunk: bytes, count: int):
        yield prefix
        for _ in range(count):
            yield chunk

    def test_undeclared_length_is_counted(self, client):
        head = (b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
                b"Content-Type: application/pdf\r\n\r\n%PDF-1.7\n")
        response = client.post(
            "/api/articles/upload",
            content=self._stream(head, b"0" * (1024 * 1024), 31),
            headers={"Content-Type": "multipart/form-data; boundary=b"},
        )
        assert response.status_code == 413
        assert response.headers["x-content-type-options"] == "nosniff"

    def test_public_endpoints_accept_only_small_bodies(self, anon_client):
        response = anon_client.post(
            "/api/auth/login",
            content=self._stream(b'{"password":"', b"a" * 1024, 128),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413

    def test_anonymous_upload_is_refused_without_reading_it(self, anon_client):
        sent = []

        def body():
            for i in range(64):
                sent.append(i)
                yield b"0" * 1024

        assert anon_client.post("/api/articles/upload", content=body()).status_code == 401


class TestSpa:
    @pytest.fixture
    def spa(self, tmp_path, monkeypatch, db_session):
        root = tmp_path / "dist"
        (root / "assets").mkdir(parents=True)
        (root / "index.html").write_text("<!doctype html><title>spa</title>")
        (root / "assets" / "app-abc123.js").write_text("console.log(1)")
        (root / ".env").write_text("SECRET=1")
        (tmp_path / "outside.txt").write_text("outside")
        (root / "link.txt").symlink_to(tmp_path / "outside.txt")
        monkeypatch.setattr(access_policy.settings, "STATIC_DIR", str(root))
        return TestClient(create_app(), base_url=BASE_URL, headers=CSRF)

    def test_serves_index_assets_and_history_fallback(self, spa):
        for path in ("/", "/articles/123", "/settings"):
            response = spa.get(path)
            assert response.status_code == 200
            assert "<title>spa</title>" in response.text
            assert response.headers["cache-control"] == "no-cache"
        asset = spa.get("/assets/app-abc123.js")
        assert asset.status_code == 200
        assert "immutable" in asset.headers["cache-control"]
        assert "javascript" in asset.headers["content-type"]

    @pytest.mark.parametrize(
        "path",
        ["/../outside.txt", "/%2e%2e/outside.txt", "/..%2foutside.txt", "/assets/..%2f..%2foutside.txt",
         "/%2fetc/passwd", "/link.txt", "/.env", "/assets/missing.js", "/a%00b.txt", "/..%5coutside.txt"],
    )
    def test_never_serves_outside_or_hidden_files(self, spa, path):
        response = spa.get(path)
        assert "outside" not in response.text and "SECRET" not in response.text
        assert "root:" not in response.text
        assert response.status_code in (200, 404)

    def test_missing_asset_is_404_not_index(self, spa):
        assert spa.get("/assets/missing.js").status_code == 404

    def test_does_not_open_the_api(self, spa):
        for path in ("/api", "/api/articles", "/api/nope", "/api/auth/login"):
            assert spa.get(path).status_code == 401
        assert spa.post("/anything").status_code == 401

    def test_missing_build_refuses_to_start(self, tmp_path, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "STATIC_DIR", str(tmp_path / "nope"))
        with pytest.raises(auth_service.StartupError):
            create_app()


class TestFilesAndUploads:
    def _upload(self, client, data, name="paper.pdf"):
        return client.post(
            "/api/articles/upload", files={"file": (name, io.BytesIO(data), "application/pdf")}
        )

    def test_round_trip_uses_a_random_name(self, fellow_client, client):
        import re

        data = make_pdf()
        response = self._upload(fellow_client, data, name="Original Name.pdf")
        assert response.status_code == 200, response.text
        url = response.json()["pdf_url"]
        assert re.fullmatch(r"/api/files/[0-9a-f]{32}\.pdf", url)
        assert "Original" not in response.text
        assert "Original" not in client.get("/api/audit").text

        served = fellow_client.get(url)
        assert served.content == data
        assert served.headers["content-type"] == "application/pdf"
        assert served.headers["x-content-type-options"] == "nosniff"
        assert served.headers["cache-control"] == "no-store"
        assert TestClient(app, base_url=BASE_URL).get(url).status_code == 401

    @pytest.mark.parametrize(
        "data,name,status",
        [
            (b"", "a.pdf", 400),
            (b"<html>not a pdf</html>", "a.pdf", 415),
            (b"MZ%PDF-1.7", "a.pdf", 415),
            (b"%PDF-1.7", "a.html", 415),
            (b"%PDF-1.7 but garbage", "a.pdf", 400),
        ],
    )
    def test_rejects_non_pdf_and_leaves_nothing_behind(self, client, data, name, status):
        from pathlib import Path

        upload_dir = Path(access_policy.settings.UPLOAD_DIR)
        before = set(upload_dir.iterdir())
        assert self._upload(client, data, name).status_code == status
        assert set(upload_dir.iterdir()) == before

    def test_size_cap(self, client, monkeypatch):
        monkeypatch.setattr(access_policy.settings, "MAX_UPLOAD_MB", 1)
        assert self._upload(client, b"%PDF-" + b"0" * (1024 * 1024)).status_code == 413

    @pytest.mark.parametrize(
        "name",
        ["..%2fapp.db", "../app.db", "..%2fsecret_key", "%2fetc%2fpasswd", "x.pdf",
         "0" * 32 + ".html", "0" * 32 + ".pdf", "0" * 32 + ".pdf%0a", "0" * 32 + ".pdf%00"],
    )
    def test_file_names_cannot_escape(self, client, name):
        response = client.get(f"/api/files/{name}")
        assert response.status_code == 404

    def test_slides_are_gone(self, client):
        assert not [p for _, p in ROUTES if p == "/api/schedule/upload"]
        assert client.put("/api/schedule/x", json={"ppt_url": "javascript:alert(1)"}).status_code in (400, 404)

    @pytest.mark.parametrize(
        "url",
        ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,x", "file:///etc/passwd",
         "//evil.example/x", "/api/settings", "https://", "https://a b.example/", "ht\ntps://x.example",
         "/api/files/../settings"],
    )
    def test_article_urls_must_be_http(self, client, url):
        import uuid

        response = client.put(
            f"/api/articles/{uuid.uuid4()}", json={"title": "T", "abstract": "A", "pdf_url": url}
        )
        assert response.status_code == 422
        assert "alert" not in response.text

    @pytest.mark.parametrize(
        "url", ["https://example.org/a.pdf?x=1", "http://example.org", "/api/files/" + "a" * 32 + ".pdf"]
    )
    def test_good_article_urls(self, client, url):
        import uuid

        response = client.put(
            f"/api/articles/{uuid.uuid4()}", json={"title": "T", "abstract": "A", "pdf_url": url}
        )
        assert response.status_code == 200


class TestSettings:
    def test_only_the_editable_settings_exist(self, client):
        rows = client.get("/api/settings").json()["settings"]
        assert {r["key"] for r in rows} == {
            "time_zone", "program_name", "ai_labeling_enabled", "ai_trainee_summaries",
            "backup_enabled", "demo_mode_button",
            "shared_fellow_login", "academic_year_start_month", "final_training_level",
            "trainee_word", "trainee_document_uploads"}

    @pytest.mark.parametrize(
        "key",
        ["login_password", "openrouter_api_key", "openrouter_base_url", "openrouter_model", "anything"],
    )
    def test_other_keys_cannot_be_read_or_written(self, client, key):
        assert client.get(f"/api/settings/{key}").status_code == 404
        assert client.put(f"/api/settings/{key}", json={"value": "https://evil.example"}).status_code == 404
        rows = client.get("/api/settings").json()["settings"]
        assert key not in {r["key"] for r in rows}

    def test_program_name(self, client, fellow_client):
        assert client.put("/api/settings/program_name", json={"value": "  GI Hub "}).status_code == 200
        assert fellow_client.get("/api/auth/verify").json()["program_name"] == "GI Hub"
        for bad in ("", "   ", "x" * 81):
            assert client.put("/api/settings/program_name", json={"value": bad}).status_code == 422

    def test_ai_labeling_switch(self, client, db_session):
        import uuid

        from crud import labels as crud_labels

        crud_labels.apply_starter_set(db_session, "Gastroenterology")

        def labels_for_new_article():
            target = f"/api/articles/{uuid.uuid4()}"
            client.put(target, json={"title": "Hepatitis C cirrhosis", "abstract": "liver"})
            return client.get(target).json()["labels"]

        assert labels_for_new_article()
        assert client.put("/api/settings/ai_labeling_enabled", json={"value": False}).status_code == 200
        assert labels_for_new_article() == []
        assert client.put("/api/settings/ai_labeling_enabled", json={"value": "maybe"}).status_code == 422
