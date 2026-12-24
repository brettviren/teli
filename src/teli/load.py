"""From files to a :class:`~teli.model.Model`.

The order is fixed, and no step can change what an earlier one decided:

1. read the tables, and declare entities;
2. settle tags: which imply which, and which entity has which;
3. give each entity its values, from itself, its tags and the defaults;
4. place entities, by their roles and [[assign]], less [[exclude]];
5. apply [[override]] to what is placed, then fill templates.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Any, NamedTuple

from teli.errors import TeliError
from teli.model import Entity, Model, Placement
from teli.model import Tag as ModelTag
from teli.schema import RULES, Kind, Schema
from teli.select import WILD, Selector
from teli.template import fill


class _Unset:
    """In place of a value: as if no table gave one, so what the code says holds."""

    def __repr__(self) -> str:
        return "unset"


UNSET = _Unset()


class Value(NamedTuple):
    value: Any  # or UNSET
    origin: str

    def settle(self, default: Any) -> tuple[Any, str]:
        """The final value, and what to say of where it came from."""
        return (default, f"unset by {self.origin}") if self.value is UNSET else self


@dataclass
class Tag:
    values: dict[str, Value] = field(default_factory=dict)
    implies: list[str] = field(default_factory=list)
    members: list[str] = field(default_factory=list)
    origin: str = ""  # empty if only mentioned


@dataclass
class Rule:
    """One [[assign]], [[exclude]] or [[override]]."""

    verb: str
    where: str
    kind: Kind
    roles: dict[str, Any]
    refs: list[str]
    but: list[str]
    values: dict[str, Value]
    adds: dict[str, Value]
    used: bool = False


def read(path: Path, text: str | None = None) -> dict:
    """A file, or the text to use in its place, as plain tables."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8") if text is None else text)
    except OSError as e:
        raise TeliError(f"{path}: {e.strerror}") from None
    except ValueError as e:  # not TOML, or not UTF-8
        raise TeliError(f"{path}: {e}") from None


def load(schema: Schema, paths: Iterable[Path | str], shared: Iterable[Path | str],
         texts: Mapping[Path | str, str]) -> Model:  # fmt: skip
    loader = _Loader(schema)
    given = {Path(p).expanduser(): t for p, t in texts.items()}
    for group, lenient in ((shared, True), (paths, False)):
        for path in group:
            path = Path(path).expanduser()
            loader.read(read(path, given.get(path)), str(path), lenient)
    return loader.model()


def _table(v, where: str) -> dict:
    if not isinstance(v, dict):
        raise TeliError(f"{where}: expected a table, not {v!r}")
    return v


def _strs(v, where: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise TeliError(f"{where}: expected a list of strings, not {v!r}")
    return v


class _Loader:
    def __init__(self, schema: Schema):
        self.schema = schema
        self.m = Model(schema)
        self.lenient = False
        self.file: dict[str, str] = {}  # setting -> the file that has it
        self.where: dict[str, dict[str, str]] = {k: {} for k in schema.kinds}
        self.own: dict[str, dict[str, dict[str, Value]]] = {k: {} for k in schema.kinds}
        self.direct: dict[str, dict[str, list[str]]] = {k: {} for k in schema.kinds}  # entity -> tags it is given
        self.tags: dict[str, dict[str, Tag]] = {k: {} for k in schema.kinds}
        self.defaults: dict[str, dict[str, Value]] = {k: {} for k in schema.kinds}
        self.rules: list[Rule] = []
        for k in schema.kinds.values():
            for name, d in k.builtin.items():
                self.entity(k, name, d, f"built-in {k.label(name)}")

    # ---- 1. reading

    def unknown(self, where: str, keys: Iterable[str], allowed: Iterable[str]) -> None:
        if keys := sorted(keys):
            text = f"{where}: unknown keys {', '.join(keys)} (known: {', '.join(sorted(allowed))})"
            if not self.lenient:
                raise TeliError(text)
            self.m.warnings.append(text)

    def values(self, k: Kind, d: dict, where: str, also: Iterable[str] = (), roles: bool = True) -> dict[str, Value]:
        """The fields and, if wanted, roles in a table.  ``also`` are keys that the caller handles.

        If that has "unset", the fields it lists are in the result as UNSET.
        """
        known = [*k.fields, *(k.roles if roles else ())]
        self.unknown(where, set(d) - {*known, *also}, {*known, *also})
        out = {}
        for key in (key for key in d if key in known):
            if key in k.fields:
                if problem := k.fields[key].problem(d[key]):
                    raise TeliError(f"{where}: {key} {problem}")
            else:
                self.role_syntax(k, key, d[key], where)
            out[key] = Value(d[key], where)
        if "unset" in also and "unset" in d:
            names = _strs(d["unset"], f"{where}: unset")
            self.unknown(f"{where}: unset", set(names) - set(known), known)
            if both := [n for n in names if n in d]:
                raise TeliError(f"{where}: {', '.join(both)}: both given and unset")
            out |= {n: Value(UNSET, where) for n in names if n in known}
        return out

    def role_syntax(self, k: Kind, role: str, v, where: str) -> None:
        if k.roles[role].kind is None:
            _strs(v, f"{where}: {role}")
        else:
            try:
                Selector.parse(v)
            except TeliError as e:
                raise TeliError(f"{where}: {role}: {e}") from None

    def read(self, data: dict, path: str, lenient: bool) -> None:
        self.lenient = lenient
        verbs = RULES if any(k.roles for k in self.schema.kinds.values()) else ()
        known = {*self.schema.tables, *self.schema.settings, *verbs}
        self.unknown(path, set(data) - known, known)
        for key, v in data.items():
            if key in self.schema.settings:
                if key in self.file:
                    raise TeliError(f"{path}: {key} is also in {self.file[key]}")
                self.file[key] = path
                self.m.settings[key] = v
            elif key in verbs:
                if not isinstance(v, list):
                    raise TeliError(f"{path}: write [[{key}]], not [{key}]")
                for n, d in enumerate(v, 1):
                    where = f"{path}: {key} #{n}"
                    self.rules.append(self.rule(key, _table(d, where), where))
            elif key in self.schema.tables:
                k, use = self.schema.tables[key]
                table = _table(v, f"{path}: [{key}]")
                if use == "defaults":
                    if self.defaults[k.name]:
                        raise TeliError(f"{path}: [{key}] is also in another file")
                    self.defaults[k.name] = self.values(k, table, f"{path}: [{key}]")
                elif use == "tags":
                    for name, d in table.items():
                        self.tag(k, name, d, f"{path}: [{key}] {name}")
                else:
                    for name, d in table.items():
                        where = f"{path}: {k.label(name)}"
                        self.entity(k, name, _table(d, where), where)

    def entity(self, k: Kind, name: str, d: Mapping, where: str) -> None:
        if name in self.own[k.name]:
            raise TeliError(f"{where}: also declared by {self.where[k.name][name]}")
        self.where[k.name][name] = where
        self.own[k.name][name] = self.values(k, dict(d), where, ("tags", "unset") if k.tags else ("unset",))
        self.direct[k.name][name] = list(_strs(d.get("tags", []), f"{where}: tags")) if k.tags else []

    def tag(self, k: Kind, name: str, d, where: str) -> None:
        if name in self.tags[k.name]:
            raise TeliError(f"{where}: also in {self.tags[k.name][name].origin}")
        if isinstance(d, list):  # NAME = [...] is short for NAME.members = [...]
            d = {"members": d}
        values = self.values(k, _table(d, where), where, ("tags", "members", "unset"))
        self.tags[k.name][name] = Tag(values, list(_strs(d.get("tags", []), f"{where}: tags")),
                                      _strs(d.get("members", []), f"{where}: members"), where)  # fmt: skip

    def rule(self, verb: str, d: dict, where: str) -> Rule:
        kinds = [k for k in self.schema.kinds.values() if k.roles and (k.assignable or verb != "assign")]
        given = [k for k in kinds if k.name in d]
        if len(given) != 1:
            raise TeliError(f"{where}: needs {'just one of ' if given else ''}{' or '.join(k.name for k in kinds)}")
        k = given[0]
        roles = {r: d[r] for r in k.roles if r in d}
        for r, v in roles.items():
            if verb == "assign":
                self.role_syntax(k, r, v, where)
            else:  # these select from what is placed, even where the role is a plain list
                try:
                    Selector.parse(v)
                except TeliError as e:
                    raise TeliError(f"{where}: {r}: {e}") from None
        if missing := set(k.roles) - set(roles) if verb == "assign" else not roles and k.roles:
            raise TeliError(f"{where}: needs {' and '.join(sorted(missing))}")
        refs = _strs(d[k.name], f"{where}: {k.name}")
        if not refs:
            raise TeliError(f"{where}: {k.name} is empty")
        rest = {key: v for key, v in d.items() if key != k.name and key not in roles}
        but, values, adds = [], {}, {}
        if verb == "assign":
            but = _strs(rest.pop("except", []), f"{where}: except")
        if verb == "override":
            for key, v in list(rest.items()):
                if key in k.fields and k.fields[key].type is list and isinstance(v, dict):
                    if set(v) != {"add"}:
                        raise TeliError(f"{where}: {key} must be a list, or {key}.add one")
                    adds[key] = Value(_strs(v["add"], f"{where}: {key}.add"), where)
                    del rest[key]
            values = self.values(k, rest, where, ("unset",), roles=False)
            if both := [key for key in adds if key in values]:
                raise TeliError(f"{where}: {', '.join(both)}: both added to and unset")
            if not values and not adds:
                raise TeliError(f"{where}: sets nothing")
        elif rest:
            self.unknown(where, rest, {*k.roles, k.name, *(["except"] if verb == "assign" else [])})
        return Rule(verb, where, k, roles, refs, but, values, adds)

    # ---- 2. tags

    def declare(self, k: Kind, refs: list[str], origin: str) -> None:
        """Declare the entities that a list introduces as X:NAME."""
        if not k.inline:
            return
        others = self.own[k.fields[k.inline].ref]
        for ref in refs:
            x, _, name = ref.partition(":")
            if ref in self.own[k.name] or ref in self.tags[k.name] or not name or x not in others:
                continue
            if name not in self.own[k.name]:
                self.where[k.name][name] = origin
                self.own[k.name][name] = {}
                self.direct[k.name][name] = []
            have = self.own[k.name][name].setdefault(k.inline, Value(x, origin))
            if have.value != x:
                raise TeliError(f"{origin}: {ref}, but {k.inline} is {have.value!r} by {have.origin}")

    def find(self, k: Kind, ref: str, where: str) -> str:
        """The entity or tag that an item of a list names."""
        if ref in self.own[k.name] or ref in self.tags[k.name]:
            return ref
        if k.inline:
            x, _, name = ref.partition(":")
            own = self.own[k.name].get(name)
            if own and k.inline in own and own[k.inline].value == x:
                return name
            if name and x not in self.own[k.fields[k.inline].ref]:
                raise TeliError(f"{where}: {ref}: no {x!r} in {k.fields[k.inline].ref}")
        raise TeliError(f"{where}: {ref}: no such name{' or tag' if k.tags else ''} in {k.name}")

    def settle_tags(self, k: Kind) -> None:
        own, tags = self.own[k.name], self.tags[k.name]
        for tag in tags.values():
            self.declare(k, tag.members, tag.origin)
        for r in self.rules:
            if r.verb == "assign" and r.kind is k:
                self.declare(k, r.refs, r.where)
        for name in [t for ts in (*self.direct[k.name].values(), *(t.implies for t in tags.values())) for t in ts]:
            tags.setdefault(name, Tag())
        for name in own:
            if name in WILD or not re.fullmatch(k.names, name):
                raise TeliError(f"{self.where[k.name][name]}: {name!r} is not a good name")
            if name in tags:
                raise TeliError(
                    f"{self.where[k.name][name]}: {name} is also a tag of {k.name}"
                    f"{f', in {tags[name].origin}' if tags[name].origin else ''}; rename the tag"
                )
        for name in tags:
            if name in WILD or not re.fullmatch(r"[^\s,+!*]+", name):
                raise TeliError(f"{tags[name].origin or k.name}: {name!r} is not a good name for a tag")
        for name, tag in tags.items():
            for ref in tag.members:
                found = self.find(k, ref, tag.origin)
                (tags[found].implies if found in tags else self.direct[k.name][found]).append(name)
        for name in tags:  # find loops even in tags that nothing has
            self.closure(k, [name])

    def closure(self, k: Kind, names: list[str], trail: tuple[str, ...] = ()) -> dict[str, tuple[str, ...]]:
        """The tags and all they imply, each with the first chain that leads to it."""
        out: dict[str, tuple[str, ...]] = {}
        for t in names:
            if t in trail:
                raise TeliError(f"{self.tags[k.name][t].origin}: tag {t} implies itself: {' > '.join((*trail, t))}")
            out.setdefault(t, (*trail, t))
            for name, how in self.closure(k, self.tags[k.name][t].implies, (*trail, t)).items():
                out.setdefault(name, how)
        return out

    # ---- 3. values

    def tag_value(self, k: Kind, name: str, have: Mapping[str, Any], key: str) -> Value | None:
        """What an entity's tags say.  A tag beats those it implies; any other two must agree."""
        giving = [t for t in have if key in self.tags[k.name][t].values]
        beaten = {b for t in giving for b in self.closure(k, [t]) if b != t}
        best = [self.tags[k.name][t].values[key] for t in giving if t not in beaten]
        for other in best[1:]:
            if other.value != best[0].value:
                raise TeliError(f"{self.where[k.name][name]}: {name}: {key} is {best[0].value!r} by {best[0].origin} "
                                f"but {other.value!r} by {other.origin}; "
                                f"give it in {k.label(name)}, or by a tag that implies both")  # fmt: skip
        return best[0] if best else None

    def settle_entities(self, k: Kind) -> None:
        for name, own in self.own[k.name].items():
            have = self.closure(k, self.direct[k.name][name])
            values: dict[str, Any] = {}
            origins = {}
            for key, declared in {**k.fields, **k.roles}.items():
                got = own.get(key) or self.tag_value(k, name, have, key) or self.defaults[k.name].get(key)
                values[key] = declared.default
                if got:
                    values[key], origins[key] = got.settle(declared.default)
            values |= {key: f({"name": name, **values}) for key, f in k.computed.items()}
            self.m._entities[k.name][name] = Entity(k.name, name, values, origins, have)
        for name, t in self.tags[k.name].items():
            values = {key: v.value for key, v in t.values.items() if v.value is not UNSET}
            unset = tuple(key for key in t.values if key not in values)
            self.m._tags[k.name][name] = ModelTag(name, tuple(dict.fromkeys(t.implies)), values, unset, t.origin)
        if k.check and (problem := k.check(self.m.entities(k.name))):
            raise TeliError(f"{k.name}: {problem}")

    # ---- 4. places

    def choices(self, k: Kind, roles: Mapping[str, Any], where: str) -> list[dict[str, Entity | str]]:
        """Every choice for the roles.  Nothing is paired with itself."""
        options = []
        for role, r in k.roles.items():
            v = roles[role]
            options.append(dict.fromkeys(v) if r.kind is None else
                           self.m.select(r.kind, self.m.selector(r.kind, v, f"{where}: {role}")))  # fmt: skip
        out = []
        for chosen in product(*options):
            entities = [x for x in chosen if isinstance(x, Entity)]
            if len(set(entities)) == len(entities):
                out.append(dict(zip(k.roles, chosen, strict=True)))
        return out

    def members(self, k: Kind, refs: list[str], where: str) -> dict[str, str]:
        """The entities a rule lists, each with how: through which tags."""
        found = [self.find(k, ref, where) for ref in refs]
        out = {}
        for name, e in self.m._entities[k.name].items():
            for f in found:
                if f == name or f in e.tags:
                    out[name] = "".join(f" > {t}" for t in reversed(e.tags.get(f, ())))
                    break
        return out

    def place(self, k: Kind) -> None:
        placed: dict[str, dict[tuple[str, ...], Placement]] = {name: {} for name in self.own[k.name]}

        def at(name: str, chosen: dict[str, Entity | str]) -> Placement:
            entity = self.m._entities[k.name][name]
            return placed[name].setdefault(tuple(map(str, chosen.values())), Placement(entity, chosen))

        for e in self.m.entities(k.name):
            where = self.where[k.name][e.name]
            missing = [r for r in k.roles if e[r] is None]
            if missing and not (k.assignable and len(missing) == len(k.roles)):
                raise TeliError(f"{where}: needs {' and '.join(missing)}")
            if not missing:
                for chosen in self.choices(k, e.values, where):
                    at(e.name, chosen).given.append(self.describe(where, {r: e[r] for r in k.roles}))
        rules = [r for r in self.rules if r.kind is k]
        for r in (r for r in rules if r.verb == "assign"):
            where = self.describe(r.where, r.roles)
            names, but = self.members(k, r.refs, r.where), self.members(k, r.but, r.where)
            for chosen in self.choices(k, r.roles, r.where):
                for name, how in names.items():
                    p = at(name, chosen)
                    if name in but:
                        p.notes.append(f"{where}{how}, which excepts it{but[name]}")
                    else:
                        p.given.append(where + how)
        every = [p for places in placed.values() for p in places.values()]
        for r in (r for r in rules if r.verb == "exclude"):
            names = self.members(k, r.refs, r.where)
            for p in self.matching(r, names, every):
                if p.given:
                    r.used = True
                    p.excluded.append(self.describe(r.where, r.roles) + names[p.name])
        overrides = [r for r in rules if r.verb == "override"]
        applies: dict[int, list[Rule]] = {}
        for r in overrides:
            for p in self.matching(r, self.members(k, r.refs, r.where), every):
                if p.present:
                    r.used = True
                    applies.setdefault(id(p), []).append(r)
        for p in every:
            if p.present:
                self.finish(k, p, applies.get(id(p), []))
        self.m.warnings += [f"{r.where}: applies to nothing" for r in rules if r.verb != "assign" and not r.used]
        self.m._placements[k.name] = every

    def describe(self, where: str, roles: Mapping[str, Any]) -> str:
        def text(v) -> str:
            return v if isinstance(v, str) else ", ".join(v)

        return f"{where} {', '.join(f'{r} = "{text(v)}"' for r, v in roles.items())}"

    def matching(self, r: Rule, names: Iterable[str], every: list[Placement]) -> list[Placement]:
        sels = {}
        for role, v in r.roles.items():
            kind = r.kind.roles[role].kind
            sels[role] = self.m.selector(kind, v, f"{r.where}: {role}") if kind else Selector.parse(v)
        return [p for p in every if p.name in names and all(
            sel.matches(str(p.at[role]), getattr(p.at[role], "tags", ())) for role, sel in sels.items())]  # fmt: skip

    # ---- 5. final values

    def finish(self, k: Kind, p: Placement, overrides: list[Rule]) -> None:
        values = {key: p.entity[key] for key in k.fields}
        origins = {key: o for key, o in p.entity.origins.items() if key in k.fields}
        by: dict[str, Value] = {}
        for r in overrides:
            for key, v in r.values.items():
                if by.setdefault(key, v).value != v.value:
                    raise TeliError(
                        f"{p}: {key} is {by[key].value!r} by {by[key].origin} "
                        f"but {v.value!r} by {v.origin}; make their selectors exclude each other"
                    )
        for key, v in by.items():
            values[key], origins[key] = v.settle(k.fields[key].default)
        for r in overrides:
            for key, v in r.adds.items():
                values[key] = list(dict.fromkeys([*(values[key] or []), *v.value]))
                origins[key] = " + ".join(filter(None, (origins.get(key), v.origin)))
        scope = {"name": p.name, **{key: v for key, v in values.items() if not k.fields[key].template}, **p.at}
        try:
            for key in (key for key, f in k.fields.items() if f.template and values[key] is not None):
                v = values[key]
                values[key] = [fill(x, scope) for x in v] if isinstance(v, list) else fill(v, scope)
        except TeliError as e:
            raise TeliError(f"{p}: {key}: {e} (from {origins.get(key, 'the code')})") from None
        p.values, p.origins = values, origins

    # ---- all of it

    def model(self) -> Model:
        kinds = self.schema.kinds.values()
        for k in kinds:
            self.settle_tags(k)
            self.settle_entities(k)
        for k in kinds:
            for f in (f for f in k.fields if k.fields[f].ref):
                for name, e in self.m._entities[k.name].items():
                    if e[f] is not None:
                        self.reference(k, name, f, e[f], e.origins.get(f, "the code"))
                for r in self.rules:
                    if r.kind is k and f in r.values and r.values[f].value is not UNSET:
                        self.reference(k, "", f, *r.values[f])
        for k in (k for k in kinds if k.roles):
            self.place(k)
        return self.m

    def reference(self, k: Kind, name: str, key: str, value, origin: str) -> None:
        other = k.fields[key].ref
        for v in value if isinstance(value, list) else [value]:
            if v not in self.own[other]:
                raise TeliError(f"{origin}: {f'{name}: ' if name else ''}{key}: no {v!r} in {other}")
