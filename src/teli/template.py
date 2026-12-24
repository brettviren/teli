"""Templates: strings with ``{field}`` and ``{role.field}``."""

from __future__ import annotations

import re
from collections.abc import Mapping

from teli.errors import TeliError

_TOKEN = re.compile(r"\{\{|\}\}|\{([^{}]*)\}|[{}]")


def fill(template: str, scope: Mapping[str, object]) -> str:
    """Fill in ``{name}`` from ``scope``, and ``{name.field}`` from the entity there.

    There are no expressions.  ``{{`` and ``}}`` stand for single braces.
    """

    def value(m: re.Match) -> str:
        token = m.group()
        if token in ("{{", "}}"):
            return token[0]
        if m.group(1) is None:
            raise TeliError(f"stray {token!r} in template {template!r}")
        name, dot, field = m.group(1).partition(".")
        try:
            got = scope[name][field] if dot else scope[name]  # type: ignore[index]
        except (KeyError, TypeError):
            raise TeliError(f"template {template!r}: no {{{m.group(1)}}} here (have {', '.join(scope)})") from None
        if got is None:
            raise TeliError(f"template {template!r}: {m.group(1)} is not set")
        return str(got)

    return _TOKEN.sub(value, template)
