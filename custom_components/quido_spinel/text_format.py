"""Safe template rendering shared by the pure wording modules (no Home Assistant import, no I/O)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def template(texts: Mapping[str, str], key: str, default: str | None = None) -> str:
    """The translated template for ``key``; a missing key degrades to ``default`` (or the key itself), never raises."""
    value = texts.get(key)
    if isinstance(value, str):
        return value
    return key if default is None else default


def render(tpl: str, **params: Any) -> str:
    """Format ``tpl`` once. Values are substituted verbatim (never re-read as templates); a template that cannot be
    formatted with the given parameters (missing/extra placeholder, bad spec) is returned unformatted instead of raising."""
    try:
        return tpl.format(**params)
    except (KeyError, IndexError, ValueError, AttributeError, TypeError):
        return tpl
