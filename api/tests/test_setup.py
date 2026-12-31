"""First-run setup, and the things a plain one-container install depends on."""

import json
import pathlib
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from config import settings
from crud import settings as crud_settings
from database import SessionLocal
from helpers import CHIEF_PASSWORD, CSRF, FELLOW_PASSWORD
from main import app
from models import AuthCredential
from services import auth_service, clock
from services.startup import run_startup

ROOT = pathlib.Path(__file__).resolve().parents[2]
BODY = {"chief_password": CHIEF_PASSWORD, "fellow_password": FELLOW_PASSWORD,
        "time_zone": "America/Chicago"}


@pytest.fixture
def fresh(db_session, monkeypatch):
    """A new install: no passwords. Setup changes TZ in process, so restore it."""
    db_session.query(AuthCredential).delete()
    db_session.commit()
    monkeypatch.setattr(settings, "TZ", "UTC")
    monkeypatch.setattr(auth_service, "_started_at", auth_service.time.monotonic())
    return db_session


def visitor(base="http://testserver"):
    return TestClient(app, base_url=base, headers=CSRF)


def test_setup_works_over_plain_http_and_signs_in_as_chief(fresh):
    client = visitor()
    assert client.get("/api/auth/setup").json() == {"needed": True, "open": True}
    response = client.post("/api/auth/setup", json=BODY)
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "chief"
    assert response.json()["time_zone"] == "America/Chicago"
    # A Secure cookie would be dropped by the browser on http://server:8480.
    assert "secure" not in response.headers["set-cookie"].lower()
    assert "strict-transport-security" not in response.headers
    assert client.get("/api/auth/verify").status_code == 200
    assert client.get("/api/auth/setup").json() == {"needed": False, "open": False}
    for password in (CHIEF_PASSWORD, FELLOW_PASSWORD):
        assert visitor().post("/api/auth/login", json={"password": password}).status_code == 200


@pytest.mark.parametrize("base,headers", [
    ("https://testserver", {}),
    ("http://testserver", {"X-Forwarded-Proto": "https"}),  # behind a proxy
])
def test_cookies_are_https_only_over_https(fresh, base, headers):
    response = visitor(base).post("/api/auth/setup", json=BODY, headers=headers)
    assert "secure" in response.headers["set-cookie"].lower()
    assert "strict-transport-security" in response.headers


def test_cannot_be_run_again(fresh):
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 201
    takeover = {**BODY, "chief_password": "someone-elses-secret-1"}
    assert visitor().post("/api/auth/setup", json=takeover).status_code == 409
    assert visitor().post(
        "/api/auth/login", json={"password": "someone-elses-secret-1"}).status_code == 401


def test_cannot_add_a_missing_role_to_an_existing_install(fresh):
    auth_service.set_password(fresh, "fellow", FELLOW_PASSWORD)
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 409


def test_closes_an_hour_after_the_start(fresh, monkeypatch):
    monkeypatch.setattr(
        auth_service, "_started_at", auth_service.time.monotonic() - 3601)
    assert visitor().get("/api/auth/setup").json() == {"needed": True, "open": False}
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 403
    assert fresh.query(AuthCredential).count() == 0


@pytest.mark.parametrize("change", [
    {"chief_password": "short"},
    {"fellow_password": CHIEF_PASSWORD},
    {"chief_password": "my-password-is-long"},
    {"time_zone": "Mars/Olympus"},
])
def test_bad_input_stores_nothing(fresh, change):
    response = visitor().post("/api/auth/setup", json={**BODY, **change})
    assert response.status_code == 422
    assert CHIEF_PASSWORD not in response.text
    assert fresh.query(AuthCredential).count() == 0


def test_needs_the_app_header(fresh):
    bare = TestClient(app, base_url="http://testserver")
    assert bare.post("/api/auth/setup", json=BODY).status_code == 403


@pytest.mark.parametrize("zone", ["Asia/Calcutta", "US/Eastern", "Europe/Kiev", "UTC"])
def test_old_zone_names_that_browsers_report_are_accepted(fresh, zone):
    response = visitor().post("/api/auth/setup", json={**BODY, "time_zone": zone})
    assert response.status_code == 201, response.text


def test_chief_can_change_the_time_zone_later(client, monkeypatch):
    monkeypatch.setattr(settings, "TZ", "UTC")
    assert client.put("/api/settings/time_zone",
                      json={"value": "Europe/London"}).status_code == 200
    assert client.get("/api/auth/verify").json()["time_zone"] == "Europe/London"
    assert client.put("/api/settings/time_zone",
                      json={"value": "nowhere"}).status_code == 422


def test_https_is_recognised_when_the_proxy_does_not_announce_it(fresh):
    """A bare nginx proxy_pass sends no X-Forwarded-Proto; browsers send Origin."""
    origin = {"Origin": "https://hub.example.org"}
    responses = [
        visitor().post("/api/auth/setup", json=BODY, headers=origin),
        visitor().post("/api/auth/login", json={"password": CHIEF_PASSWORD}, headers=origin),
    ]
    for response in responses:
        assert "secure" in response.headers["set-cookie"].lower()
    plain = visitor().post("/api/auth/login", json={"password": CHIEF_PASSWORD},
                           headers={"Origin": "http://hub:8480"})
    assert "secure" not in plain.headers["set-cookie"].lower()


def test_sessions_from_before_a_reset_stay_ended(fresh):
    """Someone claimed the install; the owner emptied the database and set it up
    again. The signing key can survive that (SECRET_KEY, or the key file)."""
    stranger = visitor()
    assert stranger.post("/api/auth/setup", json=BODY).status_code == 201
    fresh.query(AuthCredential).delete()
    fresh.commit()
    real_time = auth_service.time.time
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(auth_service.time, "time", lambda: real_time() + 60)
        mine = {**BODY, "chief_password": "the-owner-took-it-back"}
        assert visitor().post("/api/auth/setup", json=mine).status_code == 201
        assert stranger.get("/api/auth/verify").status_code == 401


def test_only_one_of_many_simultaneous_setups_wins(fresh):
    def attempt(number):
        body = {**BODY, "chief_password": f"distinct-secret-{number:03}"}
        return visitor().post("/api/auth/setup", json=body).status_code

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(attempt, range(16)))
    assert sorted(codes) == [201] + [409] * 15
    winner = f"distinct-secret-{codes.index(201):03}"
    signed_in = visitor().post("/api/auth/login", json={"password": winner})
    assert signed_in.json()["role"] == "chief"


def test_a_password_set_on_the_server_meanwhile_wins(fresh, monkeypatch):
    """``manage set-password`` runs in another process, outside the setup lock."""
    check = auth_service._password_problems

    def slow_check(db, supplied):
        problems = check(db, supplied)
        with SessionLocal() as other:
            auth_service.set_password(other, "fellow", "set-by-the-operator")
        return problems

    monkeypatch.setattr(auth_service, "_password_problems", slow_check)
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 409
    assert [c.role for c in fresh.query(AuthCredential)] == ["fellow"]


@pytest.mark.parametrize("password", ["Q" * 300, "Zq9-abcdefgh\ud800xyz"])
def test_unusable_passwords_are_not_echoed(fresh, password):
    response = visitor().post(
        "/api/auth/setup", content=json.dumps({**BODY, "chief_password": password}),
        headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    for part in ("QQQ", "Zq9", "d800", "position"):
        assert part not in response.text
    assert fresh.query(AuthCredential).count() == 0


def test_the_change_log_holds_no_password(fresh):
    client = visitor()
    assert client.post("/api/auth/setup", json=BODY).status_code == 201
    log = client.get("/api/audit").text
    assert '"setup"' in log
    assert CHIEF_PASSWORD not in log and FELLOW_PASSWORD not in log and "argon2" not in log


def test_setup_defaults_to_the_internal_medicine_labels(fresh):
    from models import Label
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 201
    names = {label.name for label in fresh.query(Label).all()}
    assert "Cardiology" in names
    assert "IBD - Crohn's Disease" not in names


def test_setup_can_choose_another_starter_set(fresh):
    from models import Label
    body = {**BODY, "starter_set": "Gastroenterology"}
    assert visitor().post("/api/auth/setup", json=body).status_code == 201
    names = {label.name for label in fresh.query(Label).all()}
    assert "IBD - Crohn's Disease" in names
    assert "Cardiology" not in names


def test_setup_can_start_with_no_labels(fresh):
    from models import Label
    body = {**BODY, "starter_set": "none"}
    assert visitor().post("/api/auth/setup", json=body).status_code == 201
    assert fresh.query(Label).count() == 0


def test_setup_defaults_to_calling_them_fellows(fresh):
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 201
    assert crud_settings.get_value(fresh, "trainee_word") == "fellow"


def test_setup_can_choose_what_trainees_are_called(fresh):
    body = {**BODY, "trainee_word": "resident"}
    response = visitor().post("/api/auth/setup", json=body)
    assert response.status_code == 201
    assert crud_settings.get_value(fresh, "trainee_word") == "resident"
    assert response.json()["trainee_word"] == "resident"


def test_an_unknown_trainee_word_is_refused(fresh):
    response = visitor().post("/api/auth/setup", json={**BODY, "trainee_word": "physician"})
    assert response.status_code == 422
    assert fresh.query(AuthCredential).count() == 0


@pytest.mark.parametrize("stored", ["Mars/Olympus", "../../etc/passwd", ""])
def test_an_unusable_stored_time_zone_falls_back(fresh, monkeypatch, stored):
    """For example a restored database naming a zone this image does not have."""
    assert visitor().post("/api/auth/setup", json=BODY).status_code == 201
    crud_settings.set_setting(fresh, "time_zone", stored)
    monkeypatch.setattr(settings, "TZ", "Europe/London")
    run_startup()
    assert settings.TZ == "Europe/London"
    clock.today()


@pytest.mark.parametrize("zone", [
    "../../etc/passwd", "/etc/passwd", "America/../UTC", "America", "", ".", "a\0b", "x" * 64])
def test_time_zone_cannot_reach_other_files(fresh, zone):
    response = visitor().post("/api/auth/setup", json={**BODY, "time_zone": zone})
    assert response.status_code == 422
    assert fresh.query(AuthCredential).count() == 0


def test_the_default_compose_file_needs_nothing_from_the_user():
    """What made a real deployment fail: fixed subnets, extra files, required values."""
    text = (ROOT / "docker-compose.yml").read_text()
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    body = "\n".join(lines)
    for forbidden in ("subnet", "ipam", "ipv4_address", "networks:", "env_file",
                      "${", "Caddyfile", "- ./", "logging", "extra_hosts"):
        assert forbidden not in body, forbidden
    assert re.search(r'"8480:8000"', body)
    assert "pull_policy: never" in body  # "missing" prints a scary pull warning
    assert "tzdata==" in (ROOT / "api" / "requirements.lock").read_text()


def test_the_image_logs_no_line_per_request():
    """Nothing limits the size of the container's log any more."""
    command = re.search(r"^CMD (\[.*\])$", (ROOT / "Dockerfile").read_text(), re.M).group(1)
    assert "--no-access-log" in json.loads(command)


def test_the_image_believes_a_proxy_on_a_private_network_only():
    """Without this every visitor behind a proxy shares one sign-in limit."""
    line = re.search(r"^ENV FORWARDED_ALLOW_IPS=(\S+)$", (ROOT / "Dockerfile").read_text(), re.M)
    trusted = line.group(1).split(",")
    assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"} <= set(trusted)
    assert "*" not in trusted and "0.0.0.0/0" not in trusted
