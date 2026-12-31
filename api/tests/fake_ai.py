"""A small AI provider for tests: OpenAI-style and Anthropic-style, on loopback.

The name of the model decides what it does; see ``ANSWERS`` and ``_chat``. Every
request is kept in ``requests``. To look at the screens with it, run
``python tests/fake_ai.py 8099`` and enter http://127.0.0.1:8099/v1 as an address.
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SUMMARY = (
    "Question: Does early endoscopy lower mortality in upper GI bleeding?\n"
    "Design and patients: Randomized trial of 516 adults at high risk.\n"
    "Main results: 30-day mortality was 8.9% with early and 6.6% with later endoscopy.\n"
    "Limitations: One center; hemodynamically unstable patients were left out.\n"
    "Take-home point: Endoscopy within 6 hours did not improve survival."
)

# model: (text, finish reason)
ANSWERS = {
    "good-model": (SUMMARY, "stop"),
    "labels-model": ('Here you go: ["hepatology", "Invented label", 7, "Hepatology"]', "stop"),
    "not-json-model": ("I would rather talk about something else.", "stop"),
    "thinking-model": ("<think>\nLet me see ** hm\n</think>\n\n" + SUMMARY, "stop"),
    "cut-model": ("Question: Does early endosc", "length"),
    "used-up-model": (None, "length"),
    "empty-model": ("", "stop"),
    "phi-model": ("The patient was MRN 00482913.", "stop"),
    "markup-model": ("# Summary\n**Bold** <img src=x onerror=alert(1)>\n* one\n\ud800", "stop"),
    "endless-model": ("x" * (2 * 1024 * 1024), "stop"),
}
STATUSES = {"no-credit-model": 402, "forbidden-model": 403, "missing-model": 404,
            "busy-model": 429, "broken-model": 500, "too-long-model": 413}


class FakeAi(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, key: str | None = None) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.key = key  # refuse any other
        self.requests: list[dict] = []
        self.release = threading.Event()  # what "waiting-model" waits for
        self.redirect_to: str | None = None
        self.error_body = b""
        self.delay = 0.0
        self.models = [*ANSWERS, "models/with-prefix", "not a model name", "vendor/large:free"]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exc) -> None:
        self.release.set()
        self.shutdown()
        self.server_close()

    @property
    def chats(self) -> list[dict]:
        return [seen for seen in self.requests if seen["method"] == "POST"]


class _Handler(BaseHTTPRequestHandler):
    server: FakeAi

    def log_message(self, *_args) -> None:
        pass

    def _send(self, status: int, body: bytes, **headers: str) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode(), **{"Content-Type": "application/json"})

    def _answer(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        self.server.requests.append({
            "method": method, "path": self.path, "body": body,
            "headers": {name.lower(): value for name, value in self.headers.items()}})
        if self.server.redirect_to:
            return self._send(302, b"", Location=self.server.redirect_to)
        sent = self.headers.get("Authorization", "")
        if self.server.key and sent != f"Bearer {self.server.key}":
            # Real providers quote the key like this.
            return self._json({"error": {"message": f"Incorrect API key provided: {sent}"}}, 401)
        if self.path.split("?")[0].endswith("/models"):
            return self._json({"data": [{"id": name} for name in self.server.models] + ["junk", {}]})
        if not self.path.endswith(("/chat/completions", "/messages")):
            return self._json({"error": "no such path"}, 404)
        self._chat(body, sent)

    def _chat(self, body: dict, sent: str) -> None:
        model = body["model"]
        time.sleep(self.server.delay)
        if model in STATUSES:
            return self._send(STATUSES[model], self.server.error_body)
        if model == "refusing-model":
            return self._send(400, self.server.error_body)
        if model == "html-model":
            return self._send(200, b"<html>Welcome to the router</html>")
        if model == "dripping-model":
            self.send_response(200)
            self.end_headers()
            try:
                while not self.server.release.wait(0.2):
                    self.wfile.write(b" ")
            except OSError:
                pass
            return
        if model == "waiting-model":
            self.server.release.wait(20)
        text, reason = ANSWERS.get(model, (SUMMARY, "stop"))
        if model == "echo-key-model":
            text = f"Your key is {sent.removeprefix('Bearer ')}"
        if model == "parts-model":
            text = [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": SUMMARY}]
        try:
            if self.path.endswith("/messages"):
                blocks = [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": text}]
                return self._json({"model": model, "content": blocks, "stop_reason": "end_turn"
                                   if reason == "stop" else "max_tokens"})
            self._json({"model": f"{model}-2026", "choices": [
                {"finish_reason": reason, "message": {"role": "assistant", "content": text}}]})
        except OSError:
            pass  # the app hung up, as it should for endless answers

    def do_GET(self) -> None:
        self._answer("GET")

    def do_POST(self) -> None:
        self._answer("POST")


if __name__ == "__main__":
    server = FakeAi(int(sys.argv[1]), key=sys.argv[2] if len(sys.argv) > 2 else None)
    server.delay = 1.5  # long enough to see the waiting state
    server.serve_forever()
