"""What the files say, once loaded: entities, where they are placed, and why."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from teli.errors import TeliError
from teli.schema import Kind, Schema
from teli.select import Selector


@dataclass(frozen=True, eq=False)
class Entity:
    """A named table, with values from its tags and the defaults mixed in.  Read only.

    ``entity["key"]`` is a field, a computed field or a role's selector as
    written; None if nothing gives it.
    """

    kind: str
    name: str
    values: Mapping[str, Any]
    origins: Mapping[str, str]  # key -> what gave its value; no entry if only the code did
    tags: Mapping[str, tuple[str, ...]]  # tag -> the tags that led to it, itself last

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class Tag:
    """A tag of one kind, as declared or only mentioned."""

    name: str
    implies: tuple[str, ...]  # directly, whether by its own `tags` or as another's member
    values: Mapping[str, Any]  # what it gives; those it unsets are not here but in ``unset``
    unset: tuple[str, ...]
    origin: str  # empty if only mentioned


@dataclass
class Placement:
    """An entity at one choice for each of its roles, such as a package on a host."""

    entity: Entity
    at: dict[str, Entity | str]  # by role; a string where the role is a plain list
    given: list[str] = field(default_factory=list)  # what places it here
    notes: list[str] = field(default_factory=list)  # what would have, but for an `except`
    excluded: list[str] = field(default_factory=list)  # what takes it away
    values: Mapping[str, Any] = field(default_factory=dict)  # final; only if present
    origins: Mapping[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.entity.name

    @property
    def present(self) -> bool:
        """Exclusion always wins."""
        return bool(self.given) and not self.excluded

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def __str__(self) -> str:
        return f"{self.name} at {', '.join(f'{r}={x}' for r, x in self.at.items())}"


class Model:
    def __init__(self, schema: Schema):
        self.schema = schema
        self.settings: dict[str, Any] = {}  # the keys the schema leaves to the tool, as written
        self.warnings: list[str] = []
        self._entities: dict[str, dict[str, Entity]] = {k: {} for k in schema.kinds}
        self._tags: dict[str, dict[str, Tag]] = {k: {} for k in schema.kinds}
        self._placements: dict[str, list[Placement]] = {k: [] for k in schema.kinds}

    def _kind(self, kind: str) -> Kind:
        try:
            return self.schema.kinds[kind]
        except KeyError:
            raise KeyError(f"no kind {kind!r}") from None

    # ---- entities

    def entities(self, kind: str) -> list[Entity]:
        self._kind(kind)
        return list(self._entities[kind].values())

    def entity(self, kind: str, name: str) -> Entity:
        self._kind(kind)
        try:
            return self._entities[kind][name]
        except KeyError:
            raise TeliError(f"no {name!r} in {kind}") from None

    def tags(self, kind: str) -> list[Tag]:
        self._kind(kind)
        return list(self._tags[kind].values())

    def selector(self, kind: str, value: str | list[str], where: str = "") -> Selector:
        """Parse a selector, every term of which must be a declared entity or tag."""
        try:
            sel = Selector.parse(value)
            if unknown := sorted(sel.terms() - set(self._entities[kind]) - set(self._tags[kind])):
                raise TeliError(f"{', '.join(unknown)}: not a name or tag in {kind}")
        except TeliError as e:
            raise TeliError(f"{where}: {e}" if where else str(e)) from None
        return sel

    def select(self, kind: str, selector: str | list[str] | Selector) -> list[Entity]:
        self._kind(kind)
        sel = selector if isinstance(selector, Selector) else self.selector(kind, selector)
        return [e for e in self._entities[kind].values() if sel.matches(e.name, e.tags)]

    # ---- placements

    def placements(self, kind: str, name: str | None = None, /, **at: Entity | str) -> list[Placement]:
        """Everything that any table says of the kind, including what is absent in the end.

        ``at`` fixes roles: ``on="haiku"``, or ``**{"from": "haiku"}``.
        """
        k = self._kind(kind)
        if unknown := set(at) - set(k.roles):
            raise KeyError(f"{kind} has no role {sorted(unknown)}")
        want = {}
        for role, x in at.items():
            want[role] = str(x)
            if other := k.roles[role].kind:
                self.entity(other, str(x))
        if name is not None:
            self.entity(kind, name)
        return [p for p in self._placements[kind]
                if name in (None, p.name) and all(str(p.at[r]) == x for r, x in want.items())]  # fmt: skip

    def items(self, kind: str, /, **at: Entity | str) -> list[Placement]:
        """What is there, with final values: ``items("packages", on="haiku")``."""
        return [p for p in self.placements(kind, **at) if p.present]

    def why(self, kind: str, name: str, /, **at: Entity | str) -> str:
        """Where a thing's presence and its values come from, as text to show."""
        entity = self.entity(kind, name)
        if not self._kind(kind).roles:
            return "\n".join([name, *_values(entity)])
        found = self.placements(kind, name, **at)
        if not found:
            place = ", ".join(f"{r}={x}" for r, x in at.items()) or "any place"
            return f"{name}: absent, as nothing gives it to {place}"
        out = []
        for p in found:
            out.append(f"{p}: {'present' if p.present else 'absent'}")
            out += [f"  {'given by':12} {w}" for w in p.given]
            out += [f"  {'not given by':12} {w}" for w in p.notes]
            out += [f"  {'excluded by':12} {w}" for w in p.excluded]
            if p.present:
                out += _values(p)
        return "\n".join(out)


def _values(x: Entity | Placement) -> list[str]:
    return [f"  {key} = {x[key]!r}  ({origin})" for key, origin in x.origins.items()]
