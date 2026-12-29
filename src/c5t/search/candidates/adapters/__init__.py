"""Scholarly-API discovery adapters; each ``search`` returns normalized candidates."""

from __future__ import annotations

from . import arxiv, crossref, openalex, semantic_scholar
from .base import AdapterError

__all__ = ["ADAPTERS", "AdapterError"]

ADAPTERS = {module.NAME: module.search for module in (arxiv, openalex, crossref, semantic_scholar)}
