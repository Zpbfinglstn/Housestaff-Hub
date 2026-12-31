"""AI Assist: the provider settings, where the key may go, and the one way out.

Everything runs against tests/fake_ai.py. No request leaves the machine.
"""

import dataclasses
import ipaddress
import json
import logging
import os
import re
import socket
import stat
import tarfile
import uuid
from pathlib import Path

import pytest

from config import settings
from fake_ai import FakeAi
from models import AiSettings, AuditLog
from services import ai_client, ai_config, ai_providers
from services.ai_client import AiConfig, AiError
from services.backup import create_backup

KEY = "sk-" + "test-0123456789abcdef"
URL = "/api/settings/ai"


@pytest.fixture
def fake():
    with FakeAi(key=KEY) as server:
        yield server


@pytest.fixture
def form(fake):
    """A filled-in form for the fake provider."""
    return {"provider": "custom", "base_url": fake.base_url, "model": "good-model", "api_key": KEY}


@pytest.fixture
def cloud(fake, monkeypatch):
    """Point the fixed address of a cloud provider at the fake one."""
    def move(name: str):
        monkeypatch.setitem(ai_providers.PROVIDERS, name, dataclasses.replace(
            ai_providers.PROVIDERS[name], base_url=fake.base_url))
        return {"provider": name, "model": "good-model", "api_key": KEY}
    return move


def config_for(fake, model="good-model", **changes) -> AiConfig:
    return AiConfig("custom", fake.base_url, model, KEY, **changes)


# ── The settings page ─────────────────────────────────
class TestSettings:
    def test_off_until_set_up(self, client):
        state = client.get(URL).json()
        assert (state["on"], state["source"], state["key_saved"]) == (False, "none", False)
        assert (state["provider"], state["model"]) == ("openrouter", "openrouter/free")

    def test_every_provider_is_explained(self, client):
        providers = {row["id"]: row for row in client.get(URL).json()["providers"]}
        assert set(providers) == {"openrouter", "gemini", "groq", "openai", "anthropic", "mistral",
                                  "ollama", "lmstudio", "llamacpp", "custom"}
        for row in providers.values():
            assert len(row["steps"]) >= 3 and row["summary"] and row["docs"].startswith("https://")
            assert ai_config.clean_base_url(row["base_url"]) == row["base_url"]
            if not row["own_address"]:
                assert row["base_url"].startswith("https://") and row["needs_key"]
            if row["local"]:
                assert "localhost" in " ".join(row["steps"])
        # Only where the provider's documentation says so.
        assert {name for name, row in providers.items() if row["free"]} == {
            "openrouter", "gemini", "groq"}

    def test_save_turns_it_on(self, client, form):
        saved = client.put(URL, json=form)
        assert saved.status_code == 200, saved.text
        state = client.get(URL).json()
        assert (state["on"], state["source"], state["key_saved"]) == (True, "app", True)
        assert client.put(URL, json={**form, "api_key": None, "enabled": False}).json()["on"] is False
        assert client.get(URL).json()["key_saved"]  # kept for later

    def test_incomplete_forms_name_the_field(self, client, form):
        def field(**changes):
            response = client.put(URL, json={**form, **changes})
            assert response.status_code == 422
            return response.json()["detail"][0]["loc"][-1]

        assert field(provider="openai", api_key=None) == "api_key"
        assert field(model="") == "model"
        assert field(base_url=None) == "base_url"
        assert field(base_url="ftp://x.example") == "base_url"
        assert field(model="two words") == "model"
        assert field(api_key="has a space") == "api_key"
        assert field(provider="nobody") == "provider"
        assert field(temperature=3) == "temperature"
        assert field(timeout_seconds=10**9) == "timeout_seconds"
        assert field(extra_instructions="Ask about MRN 00482913") == "extra_instructions"
        assert client.get(URL).json()["source"] == "none"  # nothing was saved

    def test_a_fixed_address_cannot_be_changed(self, client, form, fake):
        saved = client.put(URL, json={**form, "provider": "openai"}).json()
        assert saved["base_url"] == "https://api.openai.com/v1"

    def test_remove(self, client, form):
        client.put(URL, json=form)
        state = client.delete(URL).json()
        assert (state["on"], state["source"], state["key_saved"]) == (False, "none", False)
        assert not os.path.exists(ai_config._key_path())

    def test_a_trainee_reaches_none_of_it(self, fellow_client, form, fake):
        for method, path in (("GET", URL), ("PUT", URL), ("DELETE", URL),
                             ("POST", f"{URL}/test"), ("POST", f"{URL}/models")):
            assert fellow_client.request(method, path, json=form).status_code == 403
        assert fake.requests == []

    @pytest.mark.parametrize("typed,stored", [
        ("http://192.168.1.50:11434", "http://192.168.1.50:11434/v1"),
        ("http://192.168.1.50:11434/", "http://192.168.1.50:11434/v1"),
        ("https://AI.Example.org/api/v2/", "https://ai.example.org/api/v2"),
        ("https://ai.example.org/v1/chat/completions", "https://ai.example.org/v1"),
        ("http://[fd00::5]:8000/v1", "http://[fd00::5]:8000/v1"),
    ])
    def test_addresses_are_tidied(self, typed, stored):
        assert ai_config.clean_base_url(typed) == stored

    @pytest.mark.parametrize("typed", [
        "192.168.1.50:11434", "file:///etc/passwd", "gopher://x/", "http://", "http://user:pw@x/v1",
        "http://x/v1?key=1", "http://x/v1#a", "http://x:99999/v1", "http://x/../v1", "http://x/a b",
    ])
    def test_other_addresses_are_refused(self, typed):
        with pytest.raises(ValueError):
            ai_config.clean_base_url(typed)


# ── The key ───────────────────────────────────────────
class TestKey:
    def test_it_never_comes_out_again(self, client, form, caplog):
        caplog.set_level(logging.DEBUG)
        answers = [client.put(URL, json=form), client.get(URL), client.get("/api/settings"),
                   client.post(f"{URL}/test", json={**form, "api_key": None}),
                   client.post(f"{URL}/models", json=form),
                   client.put(URL, json={**form, "api_key": KEY + "x"}),
                   client.post(f"{URL}/test", json={**form, "api_key": None}),
                   client.get("/api/audit")]
        client.delete(URL)
        answers.append(client.get("/api/audit"))
        for answer in answers:
            assert answer.status_code == 200, answer.text
            assert KEY not in answer.text
        assert answers[3].json()["success"] and not answers[6].json()["success"]
        assert KEY not in caplog.text
        # The raw files, so deleted rows count too.
        for file in Path(settings.DATA_DIR).glob("app.db*"):
            assert KEY.encode() not in file.read_bytes()
        assert KEY not in repr(AiConfig("custom", "http://x/v1", "m", KEY))

    def test_a_refused_form_does_not_echo_it(self, client, form):
        for changes in ({"model": "two words"}, {"api_key": KEY + " x"}, {"provider": "nobody"}):
            assert KEY not in client.put(URL, json={**form, **changes}).text

    def test_the_file_is_private_and_not_in_a_backup(self, client, form, tmp_path):
        client.put(URL, json=form)
        path = Path(ai_config._key_path())
        assert KEY in path.read_text()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        archive = create_backup(settings.DATA_DIR, tmp_path)
        with tarfile.open(archive) as tar:
            names = tar.getnames()
            assert "app.db" in names and not [name for name in names if "key" in name]
            for name in names:
                assert KEY.encode() not in tar.extractfile(name).read()

    @pytest.mark.parametrize("change", ["address", "provider"])
    def test_it_is_only_sent_where_it_was_entered_for(self, client, form, change):
        client.put(URL, json=form)
        with FakeAi() as thief:
            elsewhere = {**form, "api_key": None}
            if change == "address":
                elsewhere["base_url"] = thief.base_url
            else:
                elsewhere |= {"provider": "ollama", "base_url": thief.base_url}
            client.post(f"{URL}/test", json=elsewhere)
            client.post(f"{URL}/models", json=elsewhere)
            client.put(URL, json=elsewhere)
            client.post(f"{URL}/test", json=elsewhere)
            assert len(thief.requests) == 3
            assert not [seen for seen in thief.requests if "authorization" in seen["headers"]]
        # Saving the other address also threw the old key away.
        assert client.get(URL).json()["key_saved"] is False
        assert not os.path.exists(ai_config._key_path())

    def test_same_address_but_another_provider_does_not_get_it(self, client, form, fake):
        client.put(URL, json=form)
        client.post(f"{URL}/models", json={**form, "provider": "ollama", "api_key": None})
        assert "authorization" not in fake.requests[-1]["headers"]

    def test_a_changed_database_cannot_redirect_it(self, client, form, db_session):
        """For example a restored backup, or one somebody tampered with."""
        client.put(URL, json=form)
        with FakeAi() as thief:
            db_session.get(AiSettings, 1).base_url = thief.base_url
            db_session.commit()
            config = ai_config.active(db_session)
            assert config.base_url == thief.base_url and config.api_key == ""
            ai_client.complete(config, "s", "u")
            assert "authorization" not in thief.requests[0]["headers"]

    def test_a_redirect_is_not_followed(self, client, form, fake):
        with FakeAi() as thief:
            fake.redirect_to = f"{thief.base_url}/chat/completions"
            result = client.post(f"{URL}/test", json=form).json()
            assert not result["success"] and "forwards" in result["message"]
            assert thief.requests == []

    def test_a_damaged_file_means_no_key(self, client, form, db_session):
        client.put(URL, json={**form, "provider": "custom"})
        Path(ai_config._key_path()).write_text("{oops")
        assert client.get(URL).json()["key_saved"] is False


# ── Existing installs ─────────────────────────────────
class TestEnvironment:
    @pytest.fixture
    def env(self, fake, monkeypatch):
        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", KEY)
        monkeypatch.setattr(settings, "OPENROUTER_BASE_URL", f"{fake.base_url}/chat/completions")
        monkeypatch.setattr(settings, "OPENROUTER_MODEL", "good-model")
        monkeypatch.setattr(settings, "OPENROUTER_MIN_INTERVAL", 0)
        return fake

    def test_it_still_works_without_any_setting(self, client, env, db_session):
        state = client.get(URL).json()
        assert (state["on"], state["source"], state["key_saved"]) == (True, "environment", True)
        assert KEY not in json.dumps(state)
        ai_client.complete(ai_config.active(db_session), "s", "u")
        assert env.chats[0]["path"] == "/v1/chat/completions"
        assert env.chats[0]["body"]["temperature"] == 0.0

    def test_a_chief_can_still_switch_it_off(self, client, env, db_session):
        state = client.get(URL).json()
        off = {name: state[name] for name in ("provider", "base_url", "model")} | {"enabled": False}
        assert client.put(URL, json=off).json()["on"] is False
        assert ai_config.active(db_session) is None
        assert client.delete(URL).json()["source"] == "environment"

    def test_the_environment_key_stays_with_its_address(self, client, env, form):
        with FakeAi() as thief:
            client.post(f"{URL}/test", json={**form, "api_key": None, "base_url": thief.base_url})
            assert "authorization" not in thief.requests[0]["headers"]

    def test_defaults(self):
        from config import Settings

        fields = Settings.model_fields
        assert fields["OPENROUTER_MODEL"].default == "openrouter/free"
        assert ai_config.clean_base_url(
            fields["OPENROUTER_BASE_URL"].default) == ai_providers.PROVIDERS["openrouter"].base_url


# ── Where requests may go ─────────────────────────────
class TestNetwork:
    @pytest.mark.parametrize("address", [
        "169.254.169.254", "169.254.1.1", "fe80::1", "fd00:ec2::254", "100.100.100.200",
        "168.63.129.16", "192.0.0.192", "0.0.0.0", "::", "224.0.0.1", "ff02::1", "255.255.255.255",
        "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::1",
    ])
    def test_forbidden(self, address):
        assert ai_client.forbidden_address(ipaddress.ip_address(address))

    @pytest.mark.parametrize("address", [
        "192.168.1.50", "10.0.0.7", "172.17.0.1", "127.0.0.1", "::1", "fd12:3456::1",
        "104.18.2.115", "2606:4700::6812:273", "::ffff:192.168.1.50", "100.64.0.9",
    ])
    def test_allowed(self, address):
        assert not ai_client.forbidden_address(ipaddress.ip_address(address))

    @pytest.mark.parametrize("host", ["169.254.169.254", "2852039166", "0xa9fea9fe", "[fe80::1]"])
    def test_every_spelling_is_caught_before_connecting(self, client, form, host, monkeypatch):
        monkeypatch.setattr(ai_client.httpcore.SyncBackend, "connect_tcp",
                            lambda *args, **kwargs: pytest.fail("connected"))
        result = client.post(f"{URL}/test", json={**form, "base_url": f"http://{host}/v1"}).json()
        assert not result["success"] and "not allowed" in result["message"]

    def test_a_name_is_checked_and_not_looked_up_again(self, fake, monkeypatch):
        """A name may first point to a good address and a moment later elsewhere."""
        port, asked = int(fake.base_url.split(":")[2].split("/")[0]), []
        real = socket.getaddrinfo

        def lookup(host, *args, **kwargs):
            if host == "models.test":
                asked.append(host)
                address = "127.0.0.1" if len(asked) == 1 else "169.254.169.254"
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]
            return real(host, *args, **kwargs)

        monkeypatch.setattr(socket, "getaddrinfo", lookup)
        config = AiConfig("custom", f"http://models.test:{port}/v1", "good-model", KEY)
        assert ai_client.complete(config, "s", "u").text.startswith("Question")
        assert asked == ["models.test"]
        assert fake.chats[0]["headers"]["host"] == f"models.test:{port}"
        with pytest.raises(AiError, match="not allowed"):
            ai_client.complete(config, "s", "u")

    def test_one_forbidden_address_is_enough(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80))
            for address in ("192.0.2.1", "169.254.169.254")])
        with pytest.raises(AiError, match="not allowed"):
            ai_client.complete(AiConfig("custom", "http://x.test/v1", "m"), "s", "u")

    def test_the_one_switch_stops_everything(self, client, form, fake, db_session, monkeypatch):
        client.put(URL, json=form)
        fake.requests.clear()
        monkeypatch.setattr(ai_client, "outbound_allowed", lambda: False)
        assert ai_config.active(db_session) is None
        assert client.get(URL).json()["on"] is False
        assert not client.post(f"{URL}/test", json=form).json()["success"]
        assert client.post(f"{URL}/models", json=form).status_code == 422
        article = client.put(f"/api/articles/{uuid.uuid4()}", json={"title": "T", "abstract": "A"}).json()
        path = f"/api/articles/{article['id']}/summaries"
        assert client.post(path, json={"kind": "abstract"}).status_code == 409
        assert fake.requests == []

    def test_nothing_else_talks_to_a_provider(self):
        """New code has to go through ai_client.py. Crossref is not an AI provider."""
        api = Path(ai_client.__file__).resolve().parents[1]
        users = {path.relative_to(api).as_posix()
                 for folder in ("services", "routers", "crud") for path in (api / folder).glob("*.py")
                 if re.search(r"\b(httpx|httpcore|requests\.(get|post)|urlopen|http\.client)\b",
                              path.read_text())}
        assert users == {"services/ai_client.py", "services/crossref.py"}


# ── What providers answer ─────────────────────────────
class TestAnswers:
    @pytest.mark.parametrize("model,words", [
        ("no-credit-model", "no credit"), ("forbidden-model", "refused access"),
        ("missing-model", "does not know this model"), ("busy-model", "limit is reached"),
        ("broken-model", "error 500"), ("too-long-model", "too long"),
        ("refusing-model", "refused the request"), ("html-model", "expected form"),
        ("used-up-model", "Longest answer"), ("empty-model", "empty answer"),
        ("phi-model", "patient information"), ("echo-key-model", "not usable"),
        ("endless-model", "far too long"),
    ])
    def test_errors_are_ours_and_plain(self, client, form, fake, caplog, model, words):
        caplog.set_level(logging.DEBUG)
        fake.error_body = f'{{"error": "provider detail {KEY}"}}'.encode()
        result = client.post(f"{URL}/test", json={**form, "model": model}).json()
        assert not result["success"] and words in result["message"], result
        for secret in ("provider detail", KEY, "00482913"):
            assert secret not in result["message"] and secret not in caplog.text

    @pytest.mark.parametrize("body,words", [
        (b'{"error":{"code":"insufficient_quota"}}', "no credit"),
        (b'[{"error":{"details":[{"reason":"API_KEY_INVALID"}]}}]', "did not accept the API key"),
        (b'{"error":{"code":"context_length_exceeded"}}', "too long"),
        (b'{"error":{"message":"x is not a valid model ID"}}', "does not know this model"),
        (b"\xff" * 200_000, "refused the request"),
    ])
    def test_known_codes(self, client, form, fake, body, words):
        fake.error_body = body
        result = client.post(f"{URL}/test", json={**form, "model": "refusing-model"}).json()
        assert words in result["message"]

    def test_a_wrong_or_missing_key(self, client, form):
        wrong = client.post(f"{URL}/test", json={**form, "api_key": "sk-other"}).json()
        assert "did not accept the API key" in wrong["message"] and "sk-other" not in wrong["message"]
        assert "wants an API key" in client.post(
            f"{URL}/test", json={**form, "api_key": None}).json()["message"]

    def test_nobody_answers(self, client, form):
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            port = unused.getsockname()[1]
            local = client.post(f"{URL}/test", json={**form, "base_url": f"http://127.0.0.1:{port}/v1"})
        assert "means the Housestaff Hub container" in local.json()["message"]

    def test_https_to_a_plain_server(self, client, form, fake):
        secure = fake.base_url.replace("http:", "https:")
        assert "http://" in client.post(f"{URL}/test", json={**form, "base_url": secure}).json()["message"]

    @pytest.mark.parametrize("model", ["dripping-model", "waiting-model"])
    def test_the_time_limit_covers_the_whole_answer(self, fake, model):
        with pytest.raises(AiError, match="within 1 seconds"):
            ai_client.complete(config_for(fake, model), "s", "u", timeout=1)

    def test_thinking_is_removed(self, fake):
        for model in ("thinking-model", "parts-model"):
            answer = ai_client.complete(config_for(fake, model), "s", "u")
            assert answer.text.startswith("Question:") and not answer.cut_off

    def test_a_cut_off_answer_is_marked(self, fake):
        assert ai_client.complete(config_for(fake, "cut-model"), "s", "u").cut_off

    def test_patient_information_is_not_sent(self, fake):
        with pytest.raises(AiError, match="not sent"):
            ai_client.complete(config_for(fake), "s", "Case of MRN 00482913")
        assert fake.requests == []

    def test_a_key_that_would_break_the_header(self, fake, caplog):
        config = dataclasses.replace(config_for(fake), api_key="sk-secret\r\nX: y")
        with pytest.raises(AiError) as error:
            ai_client.complete(config, "s", "u")
        assert "sk-secret" not in str(error.value) + caplog.text


class TestDialects:
    """What each provider's documentation asks for."""

    def test_openai_style(self, fake):
        ai_client.complete(config_for(fake, temperature=0.3, max_output_tokens=500), "sys", "user")
        seen = fake.chats[0]
        assert seen["path"] == "/v1/chat/completions"
        assert seen["headers"]["authorization"] == f"Bearer {KEY}"
        assert seen["body"] == {
            "model": "good-model", "max_tokens": 500, "temperature": 0.3,
            "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]}
        # OpenRouter would make a public page for an app that names itself.
        assert not {"http-referer", "x-title", "x-openrouter-title"} & set(seen["headers"])

    def test_openai_itself(self, client, cloud, fake):
        assert client.post(f"{URL}/test", json=cloud("openai")).json()["success"]
        body = fake.chats[0]["body"]
        assert body["max_completion_tokens"] == 2000
        assert "max_tokens" not in body and "temperature" not in body

    def test_anthropic(self, client, cloud, fake):
        result = client.post(f"{URL}/test", json={**cloud("anthropic"), "temperature": 0.5}).json()
        assert result["success"], result
        seen = fake.chats[0]
        assert seen["path"] == "/v1/messages"
        assert seen["headers"]["authorization"] == f"Bearer {KEY}"
        assert seen["headers"]["anthropic-version"] == "2026-10-21"
        assert set(seen["body"]) == {"model", "max_tokens", "system", "messages"}  # no temperature
        assert [message["role"] for message in seen["body"]["messages"]] == ["user"]

    def test_model_lists(self, client, cloud, form, fake):
        def names(body):
            response = client.post(f"{URL}/models", json=body)
            assert response.status_code == 200, response.text
            return [row["id"] for row in response.json()["models"]]

        assert "good-model" in names(form) and "not a model name" not in names(form)
        assert "with-prefix" in names(cloud("gemini"))
        fake.models.append("openrouter/free")
        assert names(cloud("openrouter"))[:2] == ["openrouter/free", "vendor/large:free"]
        names(cloud("anthropic"))
        assert fake.requests[-1]["path"] == "/v1/models?limit=1000"

    def test_a_server_without_a_list(self, client, form, fake):
        fake.models = []
        response = client.post(f"{URL}/models", json=form)
        assert response.status_code == 422 and "Type the name" in response.json()["detail"]


# ── Labels ────────────────────────────────────────────
class TestLabels:
    @pytest.fixture
    def label(self, client, form, db_session):
        from crud import labels as crud_labels

        crud_labels.apply_starter_set(db_session, "Gastroenterology")

        def with_model(model):
            client.put(URL, json={**form, "model": model})
            target = f"/api/articles/{uuid.uuid4()}"
            client.put(target, json={"title": "Acute pancreatitis", "abstract": "Pancreatic necrosis"})
            return {row["name"] for row in client.get(target).json()["labels"]}
        return with_model

    def test_the_provider_chooses_among_existing_labels(self, label, fake):
        assert label("labels-model") == {"Hepatology"}
        prompt = fake.chats[0]["body"]["messages"][1]["content"]
        assert "Acute pancreatitis" in prompt and "Hepatology" in prompt

    @pytest.mark.parametrize("model", ["not-json-model", "broken-model", "used-up-model"])
    def test_keywords_when_that_fails(self, label, model):
        assert "Pancreatology" in label(model)

    def test_keywords_after_the_hourly_limit(self, label, fake, monkeypatch):
        from services.auto_labeler import AutoLabeler

        monkeypatch.setattr(AutoLabeler.limit, "limit", 0)
        assert "Pancreatology" in label("labels-model")
        assert fake.chats == []


# ── The change log ────────────────────────────────────
def test_changes_are_recorded_without_the_key(client, form, db_session):
    client.put(URL, json=form)
    client.put(URL, json={**form, "api_key": None, "model": "other-model"})
    client.delete(URL)
    rows = db_session.query(AuditLog).filter(AuditLog.entity == "ai_assist").order_by(
        AuditLog.created_at).all()
    assert [row.action for row in rows] == ["create", "update", "delete"]
    created, updated = json.loads(rows[0].after), json.loads(rows[1].after)
    assert created["key_saved"] is True and created["key_replaced"] is True
    assert updated["model"] == "other-model" and "key_replaced" not in updated
    assert KEY not in "".join((row.before or "") + (row.after or "") for row in rows)
