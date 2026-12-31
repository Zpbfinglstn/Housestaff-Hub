"""The only place that talks to an AI provider.

Every outbound AI request goes through :func:`_request`, which asks
:func:`outbound_allowed` first. To switch all of it off (a demo, for example),
change that one function: labelling falls back to keywords, and the screens show
AI Assist as off.

The address may be typed by a chief, so what can be reached is limited: http and
https only, no redirects, and never a link-local or cloud-metadata address. The
name is looked up here and the connection goes to the address that was checked,
so a name cannot point somewhere else a moment later. Local networks are allowed
on purpose: that is where people run their own models.

Nothing a provider says is shown or logged, except the answer that was asked for.
Errors are our own words, because a provider may quote the key in its message.
"""

import ipaddress
import json
import logging
import re
import socket
import ssl
import time
from dataclasses import dataclass, field

import httpcore
import httpx

from services import phi_guard, storage
from services.ai_providers import ANTHROPIC_STYLE, PROVIDERS

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2026-10-21"
# Names of models as providers write them. No spaces, so it holds no sentence.
MODEL_NAME = re.compile(r"[\w~/.:@+=,-]{1,200}", re.ASCII)

_ANSWER_BYTES = 1024 * 1024
_MODEL_LIST_BYTES = 8 * 1024 * 1024  # OpenRouter's is 1 MB
_ERROR_BYTES = 64 * 1024
_MAX_MODELS = 2000
_MAX_ANSWER = 20_000


class AiError(Exception):
    """It did not work. The message is ours, says what to do, and quotes nobody."""


@dataclass(frozen=True)
class AiConfig:
    provider: str
    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    timeout_seconds: int = 60
    max_output_tokens: int = 2000
    temperature: float | None = None
    max_article_chars: int = 40_000
    extra_instructions: str = ""
    min_interval: float = 0.0  # seconds between two label requests


@dataclass(frozen=True)
class Answer:
    text: str
    model: str  # which one wrote it; a router such as openrouter/free picks one
    cut_off: bool  # it reached the length limit


def outbound_allowed() -> bool:
    """The one switch for every AI request this app makes. Off in Demo Mode."""
    return storage.demo_id() is None


# ── Where a request may go ────────────────────────────
_METADATA = frozenset(map(ipaddress.ip_address, (
    "100.100.100.200",  # Alibaba Cloud
    "168.63.129.16",  # Azure
    "192.0.0.192",  # Oracle Cloud
    "fd00:ec2::254",  # AWS, IPv6; the others are link-local
)))
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def forbidden_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Link-local, metadata, and addresses that are nobody's server."""
    if address.version == 6:
        inner = address.ipv4_mapped or address.sixtofour
        if address in _NAT64:
            inner = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if address.teredo:
            inner = address.teredo[1]
        if inner is not None:
            return forbidden_address(inner)
    if address in _METADATA:
        return True
    if address.is_loopback:  # an install without a container
        return False
    return (address.is_link_local or address.is_multicast or address.is_unspecified
            or address.is_reserved)


class _Forbidden(Exception):
    pass


class _TimedStream(httpcore.NetworkStream):
    """Ends the whole exchange at one deadline, however slowly the bytes drip."""

    def __init__(self, stream: httpcore.NetworkStream, deadline: float) -> None:
        self._stream = stream
        self._deadline = deadline

    def _left(self) -> float:
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise httpcore.ReadTimeout
        return left

    def read(self, max_bytes, timeout=None):
        return self._stream.read(max_bytes, self._left())

    def write(self, buffer, timeout=None):
        self._stream.write(buffer, self._left())

    def close(self):
        self._stream.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return _TimedStream(
            self._stream.start_tls(ssl_context, server_hostname, self._left()), self._deadline)

    def get_extra_info(self, info):
        return self._stream.get_extra_info(info)


class _GuardedNetwork(httpcore.NetworkBackend):
    """Looks the name up, checks every address, and connects to a checked one."""

    def __init__(self, deadline: float) -> None:
        self._deadline = deadline
        self._real = httpcore.SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as error:
            raise httpcore.ConnectError from error
        addresses = list(dict.fromkeys(entry[4][0].split("%")[0] for entry in found))
        if not addresses or any(
                forbidden_address(ipaddress.ip_address(address)) for address in addresses):
            raise _Forbidden
        failure = None
        for address in addresses:
            left = min(10.0, self._deadline - time.monotonic())
            if left <= 0:
                raise httpcore.ConnectTimeout
            try:
                stream = self._real.connect_tcp(address, port, left, local_address, socket_options)
                return _TimedStream(stream, self._deadline)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                failure = error
        raise failure


# ── One request ───────────────────────────────────────
def _headers(config: AiConfig) -> dict[str, str]:
    headers = {"Accept": "application/json", "Content-Type": "application/json",
               "User-Agent": "housestaff-hub"}
    if config.api_key:
        # Anything else could break out of the header, and the library would
        # quote the key in its error.
        if not re.fullmatch(r"[\x21-\x7e]{1,1000}", config.api_key):
            raise AiError("The API key has characters that no key has. Copy it again")
        headers["Authorization"] = f"Bearer {config.api_key}"
    if PROVIDERS[config.provider].style == ANTHROPIC_STYLE:
        headers["anthropic-version"] = ANTHROPIC_VERSION
    return headers


def _read(response: httpcore.Response, limit: int, whole: bool = True) -> bytes:
    body = bytearray()
    for chunk in response.iter_stream():
        body += chunk
        if len(body) > limit:
            if whole:
                raise AiError("The answer was far too long, so it was dropped")
            break
    return bytes(body[:limit])


def _refusal(config: AiConfig, status: int, body: bytes) -> str:
    """What an error status means, in words for somebody who never saw one.

    The body is only searched for known codes. None of it is passed on.
    """
    text = body.decode("utf-8", "replace").lower()

    def says(*codes: str) -> bool:
        return any(code in text for code in codes)

    # Google answers a wrong key with 400.
    if status == 401 or says("api_key_invalid", "invalid_api_key", "api key not valid"):
        if not config.api_key:
            return "This provider wants an API key, and none is saved. Enter one and try again"
        return ("The provider did not accept the API key. Copy it again, complete and without "
                "spaces, and check that it has not expired")
    if status == 402 or says("insufficient_quota"):
        return ("The account at the provider has no credit left, or its plan does not include "
                "this. Check the billing page there, or choose a free model")
    if status == 403:
        return ("The provider refused access. The key may not be allowed to use this model, or "
                "the account has a limit set")
    if status == 413 or says("context_length", "context length", "exceed_context_size",
                             "maximum context"):
        return ("The text is too long for this model. Under Advanced, lower “Longest article "
                "text”, or choose a model that reads more")
    if status == 404 or says("model_not_found", "not a valid model"):
        return ("The provider does not know this model or address. Load the model list and choose "
                "one from it. With OpenRouter, strict privacy settings can also rule out every "
                "free model")
    if status == 429:
        return ("The provider's limit is reached. Free plans allow only a few requests a minute "
                "and a day. Wait a little and try again")
    if status in (400, 422):
        return ("The provider refused the request. The model name may be wrong, or the model does "
                "not take one of the settings under Advanced. Empty the temperature and try again")
    if status in (408, 504):
        return "The provider took too long. Try again, or choose a smaller model"
    if 300 <= status < 400:
        return ("The address forwards to another one, which is not followed because the key would "
                "go along. Enter the final address")
    return f"The provider has a problem of its own (error {status}). Try again later"


def _local_hint(config: AiConfig) -> str:
    host = httpx.URL(config.base_url).host
    if host == "localhost" or host.startswith("127.") or host == "::1":
        return (". “localhost” means the Housestaff Hub container itself: use the network address "
                "of the computer that runs the model, such as http://192.168.1.50:11434/v1")
    if PROVIDERS[config.provider].own_address:
        return (". Check that the server is running, that it accepts connections from the network "
                "and not only from its own computer, and that no firewall blocks the port")
    return ". Check that this server can reach the internet, and try again"


def _request(config: AiConfig, method: str, path: str, payload: dict | None = None, *,
             timeout: float, limit: int) -> dict | list:
    """Send one request and return the decoded JSON, or raise :class:`AiError`."""
    if not outbound_allowed():
        raise AiError("AI Assist is switched off on this server")
    if not config.base_url.startswith(("https://", "http://")):
        raise AiError("The address must begin with https:// or http://")
    content = None if payload is None else json.dumps(payload).encode()
    headers = _headers(config)
    network = _GuardedNetwork(time.monotonic() + timeout)
    try:
        with httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(), max_connections=1, network_backend=network
        ) as pool, pool.stream(
            method, config.base_url + path, headers=headers, content=content
        ) as response:
            if not 200 <= response.status < 300:
                body = b"" if 300 <= response.status < 400 else _read(
                    response, _ERROR_BYTES, whole=False)
                logger.warning("AI provider answered with status %d", response.status)
                raise AiError(_refusal(config, response.status, body))
            body = _read(response, limit)
        return json.loads(body)
    except AiError:
        raise
    except _Forbidden:
        problem = "This address is not allowed: it belongs to the network's own equipment"
    except httpcore.TimeoutException:
        problem = (f"No complete answer within {round(timeout)} seconds. A model on your own "
                   "computer may still be loading: try again in a minute, or allow more time under "
                   "Advanced")
    except (ValueError, RecursionError):
        problem = "The answer was not in the expected form. Check the address: it usually ends in /v1"
    except Exception as error:
        # Only the kind of error: the text could hold the address or the key.
        logger.warning("AI request failed: %s", type(error).__name__)
        if isinstance(error.__cause__, ssl.SSLError):
            problem = ("No secure connection was possible. A server on your own network usually "
                       "has an address with http://, not https://")
        else:
            problem = "Could not connect" + _local_hint(config)
    raise AiError(problem)


# ── What the app asks for ─────────────────────────────
def _plain(value: object) -> str:
    """The text of a message: a string, or a list of parts of which some are text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(part["text"] for part in value
                       if isinstance(part, dict) and part.get("type") == "text"
                       and isinstance(part.get("text"), str))
    return ""


def _clean(text: str) -> str:
    # Some local servers leave the model's thinking in the answer.
    text = re.sub(r"(?s)^\s*<think(?:ing)?>.*?</think(?:ing)?>", "", text)
    text = "".join(char for char in text if char in "\n\t" or char.isprintable())
    return text.encode("utf-8", "ignore").decode().strip()[:_MAX_ANSWER]


def complete(config: AiConfig, system: str, user: str, *, timeout: float | None = None) -> Answer:
    """One question, one answer. Text with patient identifiers is refused both ways."""
    try:
        phi_guard.check_text(user, phi_guard.IDENTIFIERS)
    except phi_guard.PhiViolation:
        raise AiError("The text seems to contain patient information, so it was not sent") from None
    provider = PROVIDERS[config.provider]
    payload: dict = {"model": config.model, provider.length_field: config.max_output_tokens}
    if provider.style == ANTHROPIC_STYLE:
        path = "/messages"
        payload |= {"system": system, "messages": [{"role": "user", "content": user}]}
    else:
        path = "/chat/completions"
        payload["messages"] = [{"role": "system", "content": system},
                               {"role": "user", "content": user}]
    if config.temperature is not None and provider.takes_temperature:
        payload["temperature"] = config.temperature

    data = _request(config, "POST", path, payload,
                    timeout=timeout or config.timeout_seconds, limit=_ANSWER_BYTES)
    try:
        if provider.style == ANTHROPIC_STYLE:
            text, stopped = _plain(data["content"]), data.get("stop_reason") == "max_tokens"
        else:
            choice = data["choices"][0]
            text = _plain(choice["message"].get("content"))
            stopped = choice.get("finish_reason") == "length"
    except (KeyError, IndexError, TypeError, AttributeError):
        raise AiError("The provider answered, but not with a text. Try again, or choose "
                      "another model") from None
    text = _clean(text)
    if config.api_key and config.api_key in text:
        raise AiError("The answer was not usable, so it was dropped")
    if not text:
        raise AiError(
            "The model used up the allowed length before it answered. Under Advanced, raise "
            "“Longest answer”, or choose another model" if stopped else
            "The model gave an empty answer. Try again, or choose another model")
    try:
        phi_guard.check_text(text, phi_guard.IDENTIFIERS)
    except phi_guard.PhiViolation:
        raise AiError("The answer looked like it contained patient information, so it was "
                      "dropped") from None
    used = data.get("model")
    known = isinstance(used, str) and _usable_name(config, used)
    return Answer(text, used if known else config.model, stopped)


def _usable_name(config: AiConfig, name: str) -> bool:
    return bool(MODEL_NAME.fullmatch(name)) and not (config.api_key and config.api_key in name)


def list_models(config: AiConfig) -> list[dict]:
    """The models on offer as ``{id, free}``, free ones first."""
    anthropic = PROVIDERS[config.provider].style == ANTHROPIC_STYLE
    data = _request(config, "GET", "/models?limit=1000" if anthropic else "/models",
                    timeout=min(config.timeout_seconds, 30), limit=_MODEL_LIST_BYTES)
    rows = data.get("data") if isinstance(data, dict) else data
    names = set()
    for row in rows[:_MAX_MODELS] if isinstance(rows, list) else ():
        name = row.get("id") if isinstance(row, dict) else None
        if isinstance(name, str):
            name = name.removeprefix("models/") if config.provider == "gemini" else name
            if _usable_name(config, name):
                names.add(name)
    if not names:
        raise AiError("The provider sent no list of models. Type the name of the model instead")

    def free(name: str) -> bool:
        return config.provider == "openrouter" and (
            name == "openrouter/free" or name.endswith(":free"))

    ordered = sorted(names, key=lambda name: (name != "openrouter/free", not free(name), name))
    return [{"id": name, "free": free(name)} for name in ordered]
