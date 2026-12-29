"""Fake OpenAI chat server for the Pi end-to-end test: asks for one tool, then says done.

argv: PORT TOOL_JSON LOG_FILE. Streams SSE like a real server, with a usage block at the end.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

TOOL = json.loads(sys.argv[2])
LOG = sys.argv[3]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(body["messages"][-1]) + "\n")
        if any(m.get("role") == "tool" for m in body["messages"]):
            delta, finish = {"role": "assistant", "content": "done"}, "stop"
        else:
            call = {"index": 0, "id": "call_1", "type": "function"}
            call["function"] = {"name": TOOL["name"], "arguments": json.dumps(TOOL["args"])}
            delta, finish = {"role": "assistant", "tool_calls": [call]}, "tool_calls"
        usage = {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55}
        chunks = [
            {"id": "x", "model": "fake-1", "choices": [{"index": 0, "delta": delta}]},
            {
                "id": "x",
                "model": "fake-1",
                "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
                "usage": usage,
            },
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
