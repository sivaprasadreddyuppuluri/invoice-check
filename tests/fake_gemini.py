"""Stand-in for the Gemini API, for testing the real workflow without a key or internet.

It answers like a model that reads perfectly, and can be told to fail like the real one.
"""

import hashlib
import json
import math
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sample_data import EXPECTED

SIZE = 768
LIMIT = (429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                         "message": "You exceeded your current quota."}})  # fmt: skip
BAD_KEY = (400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                           "message": "API key not valid. Please pass a valid API key."}})  # fmt: skip


def embedding(text: str) -> list[float]:
    """Texts that share words get similar numbers. Enough to test the search."""
    values = [0.0] * SIZE
    for word in re.findall(r"\w{3,}", text.lower()):
        values[int(hashlib.md5(word.encode()).hexdigest(), 16) % SIZE] += 1
    length = math.sqrt(sum(value * value for value in values)) or 1
    return [value / length for value in values]


class FakeGemini:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.failure: tuple[int, dict] | None = None
        self.fails_only = ""  # for example "batchEmbedContents", if the rest still works
        self.invoice: dict = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                fake.requests.append(body)
                failure = fake.failure if fake.fails_only in self.path else None
                status, answer = failure or (200, fake.answer(self.path, body))
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, path: str, body: dict) -> dict:
        if path.endswith(":batchEmbedContents"):
            texts = [request["content"]["parts"][0]["text"] for request in body["requests"]]
            return {"embeddings": [{"values": embedding(text)} for text in texts]}
        if path.endswith(":embedContent"):
            return {"embedding": {"values": embedding(body["content"]["parts"][0]["text"])}}
        text = body["contents"][-1]["parts"][0]["text"]
        if "<invoice>" in text:
            self.invoice = next(
                invoice for invoice in EXPECTED.values()
                if invoice["reading"]["invoice_number"] in text
            )  # fmt: skip
            answer = self.invoice["reading"]
        else:
            answer = {"matches": self.invoice["matches"]}
        part = {"text": f"```json\n{json.dumps(answer)}\n```"}
        return {
            "candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
            "usageMetadata": {
                "promptTokenCount": 1,
                "candidatesTokenCount": 1,
                "totalTokenCount": 2,
            },
        }

    def stop(self) -> None:
        self.server.shutdown()
