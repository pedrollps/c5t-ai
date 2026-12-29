"""Shared test helpers for the core package: a ready-made call record."""

from __future__ import annotations

from typing import Any

import pytest

from c5t.core import call_record


@pytest.fixture
def record() -> dict[str, Any]:
    return call_record.build(
        source="gateway",
        kind="turn",
        agent="pi",
        role="author",
        status="OK",
        request_sha256="a" * 64,
        response_sha256="b" * 64,
        model_requested="m1",
        usage_counts=call_record.usage("proxy", input_tokens=10, output_tokens=3),
        latency_ms=12,
        exit_code=0,
    )
