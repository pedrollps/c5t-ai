"""The HTTP gateway (starlette). OpenAI chat-completions format on loopback only.

  POST /v1/chat/completions  model = alias      -> route, run the worker, answer
                             model = router's   -> pass through to llama-server
  POST /v1/route             decision only, nothing runs
  GET  /v1/models, /health

Every call writes one c5t.call.v1 line; the proxy path also records the token counts.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from c5t.core import call_record

from . import proxy_usage
from .config import Config
from .messages import BadMessages
from .openai_format import completion, error, stream_chunks
from .receipts import proxy_record
from .router import auth_headers
from .service import Service, TurnResult

MAX_BODY = 8 * 1024 * 1024


class BadRequest(ValueError):
    pass


async def _json_body(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise BadRequest("request body is too large")
    try:
        body = json.loads(raw or b"{}")
    except ValueError as exc:
        raise BadRequest("body is not JSON") from exc
    if not isinstance(body, dict):
        raise BadRequest("body must be a JSON object")
    return body


def _bad(message: str, status: int = 400, code: str = "bad_request") -> JSONResponse:
    return JSONResponse(error(message, "invalid_request_error", code), status_code=status)


class Gateway:
    def __init__(self, config: Config, service: Service, proxy: httpx.AsyncClient) -> None:
        self.config = config
        self.service = service
        self.proxy = proxy

    async def health(self, _request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    async def models(self, _request: Request) -> Response:
        names = [self.config.alias, self.config.router.model]
        data = [{"id": n, "object": "model", "owned_by": "c5t"} for n in names]
        return JSONResponse(
            {
                "object": "list",
                "data": data,
                "c5t": {"max_prompt_tokens": self.config.min_context()},
            }
        )

    async def route(self, request: Request) -> Response:
        try:
            body = await _json_body(request)
            if "review_of" in body:
                decision = await run_in_threadpool(self.service.review, str(body["review_of"]))
            else:
                messages = body.get("messages") or [
                    {"role": "user", "content": str(body.get("text", ""))}
                ]
                decision = await run_in_threadpool(self.service.route, messages)
        except (BadRequest, BadMessages, ValueError) as exc:
            return _bad(str(exc))
        return JSONResponse(decision.record())

    async def chat(self, request: Request) -> Response:
        try:
            body = await _json_body(request)
        except BadRequest as exc:
            return _bad(str(exc))
        model = body.get("model")
        if model == self.config.alias:
            return await self._turn(body)
        if model == self.config.router.model:
            return await self._proxy(body)
        return _bad(f"unknown model {model!r}", 404, "model_not_found")

    async def _turn(self, body: dict[str, Any]) -> Response:
        try:
            result: TurnResult = await run_in_threadpool(
                self.service.turn, body.get("messages"), str(body.get("user") or "")
            )
        except BadMessages as exc:
            return _bad(str(exc))
        extra = {**result.decision.record(), "receipt_id": result.receipt_id}
        if not result.run.ok and not result.content:
            message = f"worker failed: {result.run.error}"
            return JSONResponse(error(message, "upstream_error", "worker_failed"), status_code=502)
        if body.get("stream"):
            chunks = stream_chunks(self.config.alias, result.content, extra)
            return StreamingResponse(chunks, media_type="text/event-stream")
        return JSONResponse(completion(self.config.alias, result.content, extra))

    async def _proxy(self, body: dict[str, Any]) -> Response:
        payload = json.dumps(body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            **auth_headers(self.config.router.api_key_env),
        }
        upstream_request = self.proxy.build_request(
            "POST", "/chat/completions", content=payload, headers=headers
        )
        started = time.monotonic()
        try:
            upstream = await self.proxy.send(upstream_request, stream=True)
        except httpx.HTTPError as exc:
            self._proxy_receipt(payload, None, 0, f"upstream_down: {type(exc).__name__}", started)
            return JSONResponse(
                error("llama-server did not answer", "upstream_error", "upstream_down"), 502
            )
        media = upstream.headers.get("content-type", "application/json")
        if not body.get("stream"):
            data = await upstream.aread()
            await upstream.aclose()
            usage = proxy_usage.from_body(data)
            reply = hashlib.sha256(data).hexdigest()
            self._proxy_receipt(payload, reply, upstream.status_code, "", started, usage)
            return Response(data, status_code=upstream.status_code, media_type=media)
        return StreamingResponse(
            self._relay(upstream, payload, started), upstream.status_code, media_type=media
        )

    async def _relay(
        self, upstream: httpx.Response, payload: bytes, started: float
    ) -> AsyncIterator[bytes]:
        digest = hashlib.sha256()
        usage = proxy_usage.StreamUsage()
        try:
            async for chunk in upstream.aiter_bytes():
                digest.update(chunk)
                usage.feed(chunk)
                yield chunk
        finally:
            await upstream.aclose()
            self._proxy_receipt(
                payload, digest.hexdigest(), upstream.status_code, "", started, usage.counts()
            )

    def _proxy_receipt(
        self,
        payload: bytes,
        reply_sha: str | None,
        status: int,
        err: str,
        started: float,
        usage: dict[str, Any] | None = None,
    ) -> None:
        record = proxy_record(
            model=self.config.router.model,
            request_sha256=hashlib.sha256(payload).hexdigest(),
            response_sha256=reply_sha,
            http_status=status,
            error=err,
            latency_ms=int((time.monotonic() - started) * 1000),
            usage_counts=usage or call_record.usage(),
        )
        self.service.receipts.append(record)


def create_app(
    config: Config, service: Service, proxy_transport: httpx.AsyncBaseTransport | None = None
) -> Starlette:
    proxy = httpx.AsyncClient(
        base_url=config.router.base_url,
        timeout=httpx.Timeout(config.router.timeout_s, read=None),
        trust_env=False,  # This endpoint is restricted to loopback.
        follow_redirects=False,
        transport=proxy_transport,
    )
    gateway = Gateway(config, service, proxy)

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        yield
        await proxy.aclose()
        service.router.close()

    routes = [
        Route("/health", gateway.health, methods=["GET"]),
        Route("/v1/models", gateway.models, methods=["GET"]),
        Route("/v1/route", gateway.route, methods=["POST"]),
        Route("/v1/chat/completions", gateway.chat, methods=["POST"]),
    ]
    return Starlette(routes=routes, lifespan=lifespan)
