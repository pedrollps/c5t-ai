"""Deterministic research requests for the human-driven Perplexity workflow."""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["render_brief"]

_MAX = 2_000


def _clean(value: object, name: str, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    text = value.strip()
    if required and not text:
        raise ValueError(f"{name} must not be empty")
    if len(text) > _MAX:
        raise ValueError(f"{name} exceeds {_MAX} characters")
    return text


def render_brief(
    topic: str,
    *,
    why: str = "",
    must: Sequence[str] = (),
    avoid: Sequence[str] = (),
    format: str = "perplexity",
) -> str:
    """Render a copy-paste research request; never calls a model or the network."""
    topic = _clean(topic, "topic", required=True)
    why = _clean(why, "why")
    if format not in {"perplexity", "generic"}:
        raise ValueError("format must be 'perplexity' or 'generic'")
    must_items = [_clean(item, "must") for item in must if _clean(item, "must")]
    avoid_items = [_clean(item, "avoid") for item in avoid if _clean(item, "avoid")]
    lines = [
        "# Research request",
        "",
        f"**Tema:** {topic}",
    ]
    if why:
        lines += [f"**Por que:** {why}"]
    lines += [
        "",
        "## Perguntas",
        f"1. O que existe na literatura sobre **{topic}**, com fonte primária verificável?",
        f"2. Quais são os trabalhos mais próximos de **{topic}** e o que cada um resolve?",
        "3. Quais limitações, premissas e domínios de validade aparecem nesses trabalhos?",
        "4. Quais dados, equações ou coeficientes são citados e de onde vêm?",
        "",
        "## Critérios",
        "- Fonte primária: paper, preprint ou documentação oficial; nada de blog "
        "agregado sem fonte.",
        "- Prefira arXiv/DOI com link direto e ano identificável.",
        "- Se não houver link/DOI/arXiv, diga explicitamente `não resolvido`.",
    ]
    if must_items:
        lines += ["- Incluir: " + "; ".join(must_items)]
    if avoid_items:
        lines += ["- Evitar: " + "; ".join(avoid_items)]
    lines += _response_format()
    if format == "generic":
        lines += ["", "Adapte a consulta à sua ferramenta de busca; o formato acima é o contrato."]
    return "\n".join(lines) + "\n"


def _response_format() -> list[str]:
    return [
        "",
        "## Formato da resposta",
        "Uma linha por fonte, exatamente:",
        "",
        "`<título> | <ano> | <URL/DOI/arXiv> | <por que serve>`",
        "",
        "Não invente título, autor, ano, DOI ou arXiv. Se não souber, escreva `não resolvido`.",
        "",
        "Cole a resposta num arquivo e rode:",
        "",
        "`c5t-candidates import --from resposta.txt --out candidates.toml`",
    ]
