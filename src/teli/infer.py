"""A schema worked out from the files themselves, for when no tool declares one.

This is a reading by shape and by custom, not a substitute for a tool's own
schema: any key is taken to be a field, so a misspelled one goes unseen.  Tags,
selectors, references and rules get the usual checks.  Of the top-level tables,

- [hosts], [tags] and [defaults] are those of :mod:`teli.hosts`;
- one that holds only tables is a kind of entity;
- one whose names the entities or rules of a kind use as tags holds its tags;
- any other is a setting, left alone.

Whatever had to be assumed is in ``Inferred.notes``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from teli.errors import TeliError
from teli.hosts import HOSTS
from teli.schema import RESERVED, RULES, Field, Kind, Role, Schema
from teli.select import WILD, Selector

HOST_ROLES = ("on", "from", "to", "where", "host", "hosts")  # by custom, these select hosts
_HEAD = re.compile(r"\{([A-Za-z_][\w-]*)(?:\.[\w-]+)?\}")


@dataclass
class Inferred:
    schema: Schema
    notes: list[str]


@dataclass
class _Kind:
    """A kind in the making."""

    name: str
    table: str
    entities: dict[str, dict] = field(default_factory=dict)
    tags: str | None = None
    given: dict[str, list] = field(default_factory=dict)  # key -> every value that a table gives it
    roles: dict[str, str | None] = field(default_factory=dict)
    refs: dict[str, str] = field(default_factory=dict)  # field -> kind
    adds: set[str] = field(default_factory=set)  # fields that an override adds to
    lists: list[str] = field(default_factory=list)  # every item that names one of these, or a tag
    inline: str | None = None
    builtin: set[str] = field(default_factory=set)

    def see(self, d: Mapping[str, Any]) -> None:
        for key, v in d.items():
            if key not in ("tags", "unset"):
                self.given.setdefault(key, []).append(v)
        for key in _strings(d.get("unset")):
            self.given.setdefault(key, [])


def _is_strings(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _strings(v) -> list[str]:
    return v if _is_strings(v) else []


def _tables(v) -> bool:
    return isinstance(v, dict) and bool(v) and all(isinstance(x, dict) for x in v.values())


def _singular(name: str) -> str:
    return name[:-3] + "y" if name.endswith("ies") else name.removesuffix("s")


def _alike(a: str, b: str) -> bool:
    """Whether they are the same word, give or take a plural."""
    return _singular(a) == _singular(b)


def _selects(v, names: Iterable[str]) -> bool:
    """Whether a value is a selector with some term among the names."""
    try:
        sel = Selector.parse(v)
    except TeliError:
        return False
    return any(term in WILD or term in names for alt in sel.alternatives for _, term in alt)


def infer(files: Mapping[str, dict]) -> Inferred:
    """The schema for these files, given as path -> contents."""
    return _Infer(files).result()


class _Infer:
    def __init__(self, files: Mapping[str, dict]):
        self.notes: list[str] = []
        self.kinds: dict[str, _Kind] = {}
        self.tables: dict[str, dict] = {}  # merged over the files, less those of the hosts
        self.rules: list[tuple[str, str, dict]] = []  # verb, where, table
        self.settings: set[str] = set()
        self.has_hosts = any("hosts" in data for data in files.values())
        self.host_names: set[str] = set()
        for path, data in files.items():
            for key, v in data.items():
                if key in RULES and isinstance(v, list):
                    self.rules += [(key, f"{path}: {key} #{n}", d) for n, d in enumerate(v, 1) if isinstance(d, dict)]
                elif self.has_hosts and key in (HOSTS.table, HOSTS.tags, HOSTS.defaults):
                    self.see_hosts(key, v)
                elif isinstance(v, dict):
                    self.tables.setdefault(key, {}).update(v)
                    self.settings.add(key)
                elif key not in RULES:
                    self.settings.add(key)
        self.rules.sort(key=lambda r: RULES.index(r[0]))  # an [[assign]] says most about its kind

    def see_hosts(self, key: str, v) -> None:
        if key != HOSTS.defaults and isinstance(v, dict):
            self.host_names |= set(v)
            for d in v.values():
                self.host_names |= set(_strings(d.get("tags") if isinstance(d, dict) else d))

    def result(self) -> Inferred:
        self.find_kinds()
        for k in self.kinds.values():
            self.find_roles(k)
        for k in self.kinds.values():
            self.find_refs(k)
        self.drop_impossible()
        used = {t for k in self.kinds.values() for t in (k.table, k.tags)}
        kinds = [self.build(k) for k in self.kinds.values()]
        return Inferred(Schema(*([HOSTS] if self.has_hosts else []), *kinds, settings=self.settings - used), self.notes)

    # ---- which table is what

    def find_kinds(self) -> None:
        ruled = [(verb, d, key) for verb, where, d in self.rules if (key := self.ruled(d, where))]
        entities = {t: d for t, d in self.tables.items() if _tables(d)}
        listed: dict[str, set[str]] = {}
        for _, d, key in ruled:
            listed.setdefault(key, set()).update(d[key], _strings(d.get("except")))
        # a table of tags has the names that a kind's entities or rules use
        tags: dict[str, str] = {}  # table -> the kind's table, or its name in the rules
        for t, d in self.tables.items():
            if not all(isinstance(x, dict) or _is_strings(x) for x in d.values()):
                continue
            by_rule = [key for key, refs in listed.items() if refs & set(d) and not _alike(key, t)]
            by_tag = [e for e, es in entities.items() if e != t and any(set(_strings(x.get("tags"))) & set(d)
                                                                       for x in es.values())]  # fmt: skip
            by_name = [e for e in entities if t in (f"{e}_tags", f"{_singular(e)}_tags")]
            members = {m for x in d.values() for m in _strings(x.get("members") if isinstance(x, dict) else x)}
            by_member = [e for e, es in entities.items() if e != t and members & set(es)]
            if found := by_rule or by_tag or by_name or by_member:
                tags[t] = found[0]
        for t, d in entities.items():
            if t not in tags:
                name = next((key for key in listed if _alike(key, t)), t)
                self.kinds[name] = _Kind(name, t, d)
        for name in listed:
            if name not in self.kinds:  # only in rules, declared there as X:NAME
                table = next((x for x in (name, f"{name}_table") if x not in self.tables), name)
                self.kinds[name] = _Kind(name, table)
        for t, of in tags.items():
            k = next(k for k in self.kinds.values() if of in (k.name, k.table)) if of not in tags else None
            if k is None or k.tags:
                self.notes.append(f"[{t}]: not clear what this is; left alone")
                continue
            k.tags = t
        for k in self.kinds.values():
            for d in k.entities.values():
                k.see(d)
            for d in self.tables.get(k.tags or "", {}).values():
                if isinstance(d, dict):
                    k.see({key: v for key, v in d.items() if key != "members"})
                k.lists += _strings(d.get("members") if isinstance(d, dict) else d)
            if not k.tags and any("tags" in d for d in k.entities.values()):
                k.tags = f"{k.table}_tags"  # tags that are only mentioned
        for verb, d, key in ruled:
            k = self.kinds[key]
            k.lists += [*d[key], *_strings(d.get("except"))]
            rest = {x: v for x, v in d.items() if x not in (key, "except")}
            if verb == "override":
                k.adds |= {x for x, v in rest.items() if isinstance(v, dict) and set(v) == {"add"}}
                k.see({x: v for x, v in rest.items() if x not in k.adds})
            else:
                for x, v in rest.items():
                    k.roles[x] = None
                    if verb == "assign":  # an [[exclude]] has a selector even for a plain list
                        k.given.setdefault(x, []).append(v)

    def ruled(self, d: dict, where: str) -> str | None:
        """The key of a rule that lists what it is about."""
        lists = [key for key, v in d.items() if _is_strings(v) and v and key not in ("except", "unset")]

        def likely(key: str) -> tuple:
            items = {*d[key], *(x.partition(":")[0] for x in d[key])}
            return (any(_alike(key, t) for t in self.tables), key not in HOST_ROLES,
                    any(items & set(t) for t in self.tables.values()))  # fmt: skip

        if not lists:
            raise TeliError(f"{where}: needs a list of what it applies to")
        return max(lists, key=likely)

    # ---- what a kind's keys are

    def find_roles(self, k: _Kind) -> None:
        for key, vs in k.given.items():
            if key in k.roles:
                continue
            other = self.kind_like(key, k)
            texts = [x for v in vs for x in ([v] if isinstance(v, str) else _strings(v))]
            if key == "on" or key in HOST_ROLES and any(_selects(v, self.host_names) for v in vs):
                k.roles[key] = None
            elif other and any(_selects(v, other.entities) for v in vs) and set(texts) - set(other.entities):
                k.roles[key] = None  # more than the name of one
            elif vs and all(_is_strings(v) for v in vs) and self.is_filled(k, key):
                k.roles[key] = None
        for key in k.roles:
            vs = k.given.get(key, [])
            if key in HOST_ROLES:
                if not self.has_hosts:
                    raise TeliError(f"{k.name}: {key!r} selects hosts, but no file has [hosts]; "
                                    "give the hosts file too")  # fmt: skip
                k.roles[key] = "hosts"
            elif other := self.kind_like(key, k):
                k.roles[key] = other.name
            elif self.has_hosts and any(isinstance(v, str) for v in vs):
                k.roles[key] = "hosts"

    def kind_like(self, key: str, k: _Kind) -> _Kind | None:
        return next((o for o in self.kinds.values() if o is not k and o.entities
                     and (_alike(key, o.name) or _alike(key, o.table))), None)  # fmt: skip

    def heads(self, k: _Kind, key: str) -> set[str]:
        """What the strings that a key has would be filled in with."""
        texts: Iterator[str] = (x for v in k.given.get(key, []) for x in ([v] if isinstance(v, str) else _strings(v)))
        return {head for text in texts for head in _HEAD.findall(text)}

    def is_filled(self, k: _Kind, role: str) -> bool:
        return any(role in self.heads(k, key) for key in k.given if key != role)

    def find_refs(self, k: _Kind) -> None:
        for key, vs in k.given.items():
            other = self.kind_like(key, k)
            if key not in k.roles and other and any(isinstance(v, str) and v in other.entities for v in vs):
                k.refs[key] = other.name
                other.builtin |= {v for v in vs if isinstance(v, str)} - set(other.entities)
        # X:NAME in a list, where X is an entity of another kind
        known = {*k.entities, *self.tables.get(k.tags or "", {})}
        prefixes = {x for x, colon, name in (i.partition(":") for i in k.lists if i not in known) if colon and name}
        for other in self.kinds.values():
            if other is not k and prefixes & set(other.entities):
                k.inline = next((f for f, of in k.refs.items() if of == other.name), _singular(other.name))
                k.refs[k.inline] = other.name
                k.given.setdefault(k.inline, [])
                other.builtin |= prefixes - set(other.entities)
                break

    # ---- the outcome

    def drop_impossible(self) -> None:
        """Leave alone what no schema could declare."""
        while True:
            placed = {k.name for k in self.kinds.values() if k.roles}
            for k in self.kinds.values():
                if bad := {*k.given, *k.adds} & (RESERVED | placed):
                    break
            else:
                return
            self.notes.append(f"[{k.table}]: left alone, as {', '.join(sorted(bad))} can not be a key of an entity")
            del self.kinds[k.name]
            for o in self.kinds.values():
                o.refs = {f: of for f, of in o.refs.items() if of != k.name}
                o.roles = {r: of for r, of in o.roles.items() if of != k.name}
                o.inline = o.inline if o.inline in o.refs else None

    def build(self, k: _Kind) -> Kind:
        fields = {}
        for key in dict.fromkeys([*k.given, *sorted(k.adds)]):
            if key in k.roles:
                continue
            vs = k.given.get(key, [])
            template = False
            if (heads := self.heads(k, key)) & set(k.roles):
                strange = heads - {"name", *k.roles, *k.given}
                template = not strange
                if strange:
                    nothing = ", ".join(sorted(strange))
                    self.notes.append(f"{k.name}: {key} is not filled in, as nothing gives {nothing}")
            is_list = key in k.adds or bool(vs) and all(map(_is_strings, vs))
            fields[key] = Field(list if is_list else object, ref=k.refs.get(key), template=template)
        if k.builtin:
            self.notes.append(f"{k.name}: no table declares {', '.join(sorted(k.builtin))}; "
                              "taken to be built in to the tool")  # fmt: skip
        return Kind(k.name, fields, {r: Role(of) for r, of in k.roles.items()}, table=k.table, tags=k.tags,
                    assignable=bool(k.roles), inline=k.inline, builtin={name: {} for name in sorted(k.builtin)},
                    names=r"(?s:.+)")  # fmt: skip
