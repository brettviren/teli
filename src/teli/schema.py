"""What a tool declares: its kinds of entity and the shape of their tables."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from teli.model import Entity, Model

RULES = ("assign", "exclude", "override")
RESERVED = {"name", "tags", "members", "except", "unset"}
_CALLED = {str: "a non-empty string", int: "an integer", float: "a number", bool: "true or false",
           list: "a list of strings", dict: "a table"}  # fmt: skip


@dataclass(frozen=True)
class Field:
    """One key of an entity.  ``type`` is str, int, float, bool, dict, list (of strings) or object (anything)."""

    type: type = str
    default: Any = None
    choices: tuple[str, ...] = ()
    ref: str | None = None  # the kind of entity that the value names
    template: bool = False  # filled in for each placement; any other string is left alone

    def problem(self, v: object) -> str | None:
        """What is wrong with a value, if anything."""
        if self.type is float:
            ok = isinstance(v, int | float) and not isinstance(v, bool)
        elif self.type is int:
            ok = type(v) is int
        elif self.type is list:
            ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
        else:
            ok = isinstance(v, self.type) and v != ""
        if not ok:
            return f"must be {_CALLED.get(self.type, self.type.__name__)}, not {v!r}"
        if self.choices and v not in self.choices:
            return f"must be one of {', '.join(self.choices)}, not {v!r}"
        return None


@dataclass(frozen=True)
class Role:
    """What an entity ranges over: a selector over a kind, or a plain list of strings if ``kind`` is None."""

    kind: str | None
    default: str | list[str] | None = None


@dataclass(frozen=True)
class Kind:
    """A kind of entity and the top-level tables that describe it.

    In ``fields`` a bare type stands for ``Field(type)``.  In ``roles`` a
    string stands for ``Role(kind)`` and ``list`` for ``Role(None)``.
    """

    name: str  # also the key that lists entities in [[assign]], [[exclude]] and [[override]]
    fields: Mapping[str, Any] = field(default_factory=dict)
    roles: Mapping[str, Any] = field(default_factory=dict)
    table: str = ""  # holds the entities, [TABLE.NAME]; by default the kind's name
    tags: str | None = None  # holds the kind's tags, [TAGS.NAME] or NAME = [MEMBERS]
    defaults: str | None = None  # holds values for entities that give none
    assignable: bool = False  # [[assign]] may place these, so they need not give their roles
    inline: str | None = None  # a field with a ref: "X:NAME" in a list declares NAME with this field = X
    builtin: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # entities no file declares
    computed: Mapping[str, Callable[[dict], Any]] = field(default_factory=dict)  # from name and values
    names: str = r"[^\s,+!*]+"  # what a name may look like
    check: Callable[[list[Entity]], str | None] | None = None  # what is wrong with all of them, if anything

    def __post_init__(self):
        def as_role(r) -> Role:
            return r if isinstance(r, Role) else Role(None if r is list else r)

        put = object.__setattr__
        put(self, "table", self.table or self.name)
        put(self, "fields", {n: f if isinstance(f, Field) else Field(f) for n, f in self.fields.items()})
        put(self, "roles", {n: as_role(r) for n, r in self.roles.items()})

    def label(self, name: str) -> str:
        """How the entity's table is written."""
        return f"[{self.table}.{name if re.fullmatch(r'[A-Za-z0-9_-]+', name) else f'"{name}"'}]"


class Schema:
    """The kinds a tool uses, and the ``settings``: other top-level keys, which it reads by itself."""

    def __init__(self, *kinds: Kind, settings: Iterable[str] = ()):
        self.kinds = {k.name: k for k in kinds}
        self.settings = frozenset(settings)
        self.tables: dict[str, tuple[Kind, str]] = {}
        placed = {k.name for k in kinds if k.roles}
        if len(self.kinds) != len(kinds):
            raise ValueError("two kinds have the same name")
        for k in kinds:
            for table, use in ((k.table, "entities"), (k.tags, "tags"), (k.defaults, "defaults")):
                if table and (table in self.tables or table in self.settings or table in RULES):
                    raise ValueError(f"{k.name}: the table [{table}] has another use")
                if table:
                    self.tables[table] = (k, use)
            keys = [*k.fields, *k.roles, *k.computed]
            if bad := {n for n in keys if keys.count(n) > 1 or n in RESERVED or n in placed}:
                raise ValueError(f"{k.name}: not available as names of fields or roles: {sorted(bad)}")
            refs = {f.ref for f in k.fields.values()} | {r.kind for r in k.roles.values()}
            if missing := refs - {None} - set(self.kinds):
                raise ValueError(f"{k.name}: no such kinds: {sorted(missing)}")
            if k.inline and not (k.inline in k.fields and k.fields[k.inline].ref):
                raise ValueError(f"{k.name}: inline must name a field with a ref")
            if not k.roles and (k.assignable or any(f.template for f in k.fields.values())):
                raise ValueError(f"{k.name}: assignable kinds and templates need roles")

    def load(self, *paths: Path | str, shared: Iterable[Path | str] = (),
             texts: Mapping[Path | str, str] | None = None) -> Model:  # fmt: skip
        """Read the files as one model, checking everything for every declared entity.

        Unknown keys are errors, but only warnings in ``shared`` files: those
        reach every account before a tool that knows a new key does.  ``texts``
        gives contents to use in place of what a file has now.
        """
        from teli.load import load

        return load(self, paths, shared, texts or {})
