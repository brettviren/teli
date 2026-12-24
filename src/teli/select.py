"""Selectors: which entities of one kind something applies to.

    "seat"            entities tagged seat, or named seat
    "home+seat"       tagged home AND seat
    "work+!laptop"    work but not laptop
    "haiku, hokum"    either (a list of strings is the same as joining with commas)
    "*"               every declared entity ("any" is a synonym)

``,`` binds loosest, then ``+``, then ``!``.  There are no parentheses.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from teli.errors import TeliError

# What a selector can name.  A kind may be stricter about its entities' names.
NAME_RE = re.compile(r"[^\s,+!*]+")
WILD = ("*", "any")


@dataclass(frozen=True)
class Selector:
    """``"a+b, c+!d"`` is (a and b) or (c and not d)."""

    text: str
    alternatives: tuple[tuple[tuple[bool, str], ...], ...]  # OR of ANDs of (negated, term)

    @classmethod
    def parse(cls, value: str | list[str]) -> Selector:
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            raise TeliError(f'expected a selector, like "home+seat", not {value!r}')
        joined = ",".join(value)
        alts = []
        for alt in joined.split(","):
            terms = []
            for term in alt.split("+"):
                term = term.strip()
                negated = term.startswith("!")
                term = term[1:].strip() if negated else term
                if not (term in WILD or NAME_RE.fullmatch(term)):
                    raise TeliError(f"bad selector {joined!r}")
                terms.append((negated, term))
            alts.append(tuple(terms))
        return cls(", ".join(v.strip() for v in value), tuple(alts))

    def matches(self, name: str, tags: Iterable[str] = ()) -> bool:
        have = {name, *tags, *WILD}
        return any(all((term in have) != negated for negated, term in alt) for alt in self.alternatives)

    def terms(self) -> set[str]:
        """Every name or tag the selector mentions (not ``*``)."""
        return {term for alt in self.alternatives for _, term in alt if term not in WILD}

    def __str__(self) -> str:
        return self.text
