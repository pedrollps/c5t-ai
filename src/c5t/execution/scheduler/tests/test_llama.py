"""The llama-server calls: schema checked again on our side, cache counts read from timings."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import jsonschema
import pytest

from c5t.execution.scheduler.llama import RECEIPT_WORDS, SchemaError, chat, complete


class _Fake(BaseHTTPRequestHandler):
    reply = "{}"
    seen: ClassVar[list[dict]] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.seen.append({"path": self.path, **body})
        timings = {"prompt_n": 12, "cache_n": 30, "prompt_ms": 4.5, "predicted_ms": 2.0}
        if self.path == "/completion":
            out = {"content": _Fake.reply, "timings": timings}
        else:
            out = {"choices": [{"message": {"content": _Fake.reply}}], "timings": timings}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args) -> None:
        return None


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_schema_goes_to_the_server_and_the_answer_is_checked(server) -> None:
    _Fake.reply = json.dumps(
        {"claim": "Re-engage em 0,59 s, ação lenta", "method": "trace", "origin": "MEASURED"}
    )
    answer = chat(server, [{"role": "user", "content": "x"}], schema=RECEIPT_WORDS)
    assert answer.data["origin"] == "MEASURED"
    assert answer.cached_tokens == 30 and answer.prompt_tokens == 12
    assert _Fake.seen[-1]["response_format"]["type"] == "json_schema"
    assert _Fake.seen[-1]["cache_prompt"] is True


def test_a_wrong_answer_is_refused(server) -> None:
    _Fake.reply = json.dumps({"claim": "x", "method": "y", "origin": "GUESSED"})
    with pytest.raises(SchemaError):
        complete(server, "x", schema=RECEIPT_WORDS)
    assert _Fake.seen[-1]["path"] == "/completion" and "json_schema" in _Fake.seen[-1]


def test_receipt_text_allows_accents_and_bounds_length() -> None:
    ok = {"claim": "Força de aperto mínima", "method": "Z3", "origin": "DERIVED"}
    jsonschema.validate(ok, RECEIPT_WORDS)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(ok | {"claim": "x" * 201}, RECEIPT_WORDS)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(ok | {"claim": "line\nbreak"}, RECEIPT_WORDS)


def test_cli_receipt_call(server, capsys) -> None:
    from c5t.execution.scheduler.cli import main

    _Fake.reply = json.dumps({"claim": "late", "method": "trace", "origin": "MEASURED"})
    assert main(["receipt", "--url", server]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] and out["cached_tokens"] == 30
