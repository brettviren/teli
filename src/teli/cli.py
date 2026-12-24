"""The ``teli`` command: check any teli files, and show what they come to."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from collections.abc import Callable, Iterator
from functools import wraps
from pathlib import Path

import click

from teli import hosts
from teli.errors import TeliError
from teli.infer import infer
from teli.load import read
from teli.model import Entity, Model, Placement, Tag
from teli.schema import RULES, Kind, Schema


class _Group(click.Group):
    def invoke(self, ctx: click.Context):
        try:
            return super().invoke(ctx)
        except TeliError as e:
            raise click.ClickException(str(e)) from None


@click.group(cls=_Group, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="teli")
def cli():
    """Check TOML files that use teli's language, and show what they come to.

    All FILES of a command are read as one model, so give the hosts file and a
    tool's own file together:

        teli tree ~/.config/hosts.toml ~/.config/per/config.toml

    What the tables mean is worked out from the files.  That finds bad
    selectors, references, tags and conflicts, but not misspelled keys.  For
    those, name the tool's own schema with --schema.
    """


def _schema(spec: str) -> Schema:
    """The schema at FILE.py[:NAME] or MODULE[:NAME]."""
    where, _, name = spec.partition(":")
    try:
        if where.endswith(".py"):
            path = Path(where).expanduser()
            found = importlib.util.spec_from_file_location(f"_teli_schema_{path.stem}", path)
            module = importlib.util.module_from_spec(found)
            sys.modules[found.name] = module  # dataclasses look there
            found.loader.exec_module(module)
        else:
            module = importlib.import_module(where)
    except Exception as e:  # whatever the tool's code may raise
        raise click.BadParameter(f"{where}: {type(e).__name__}: {e}", param_hint="--schema") from None
    schemas = {n: v for n, v in vars(module).items() if isinstance(v, Schema)}
    if name in schemas:
        return schemas[name]
    if not name and len(schemas) == 1:
        return next(iter(schemas.values()))
    problem = f"no schema {name}" if name else "has several schemas" if schemas else "has no schema"
    raise click.BadParameter(f"{where}: {problem}{f' (try {', '.join(schemas)})' if schemas else ''}",
                             param_hint="--schema")  # fmt: skip


def _load(files: tuple[Path, ...], spec: str | None) -> tuple[Model, list[str]]:
    """The model, and what was assumed to make it."""
    files = tuple(dict.fromkeys(files))
    data = {p: read(p) for p in files}
    notes: list[str] = []
    if spec:
        schema = _schema(spec)
    else:
        inferred = infer({str(p): d for p, d in data.items()})
        schema, notes = inferred.schema, inferred.notes
    # Only the hosts file is shared by tools, so only there may a key be new to this one.
    own = {*schema.settings, *RULES, *(t for t, (k, _) in schema.tables.items() if k.name != "hosts")}
    shared = [p for p in files if "hosts" in data[p] and not own & set(data[p])]
    model = schema.load(*(p for p in files if p not in shared), shared=shared)
    return model, notes


def _command(f: Callable) -> Callable:
    """A command on FILES, which gets the model.  Warnings go to stderr."""

    @cli.command()
    @click.argument("files", nargs=-1, required=True,
                    type=click.Path(exists=True, dir_okay=False, path_type=Path))  # fmt: skip
    @click.option("-s", "--schema", metavar="FILE.py[:NAME]",
                  help="File (or module) with the tool's Schema; it is run. Default: go by the files.")  # fmt: skip
    @wraps(f)
    def command(files, schema, **kw):
        model, notes = _load(files, schema)
        for w in model.warnings:
            click.echo(f"warning: {w}", err=True)
        if f.__name__ == "check":
            kw["notes"] = notes
        return f(model, **kw)

    command.params.sort(key=lambda p: p.name == "files")  # any other argument goes before the files
    return command


_kind = click.option("-k", "--kind", help="Only this kind of entity, such as hosts or packages.")
_host = click.option("-H", "--host", help="Only on this host, by name or alias.")


def _kinds(m: Model, only: str | None) -> list[Kind]:
    if only is None:
        return list(m.schema.kinds.values())
    if only not in m.schema.kinds:
        raise click.BadParameter(f"no kind {only!r} (have {', '.join(m.schema.kinds)})", param_hint="--kind")
    return [m.schema.kinds[only]]


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


# ---- check


@_command
def check(m: Model, notes: list[str]):
    """Check the files, and say how they are read.

    Fails if there is an error.  Notes are about what had to be assumed.
    """
    for k in m.schema.kinds.values():
        entities, placed = m.entities(k.name), m.items(k.name)
        parts = [f"[{k.table}]"]
        if k.tags and (tags := m.tags(k.name)):
            parts.append(f"{_count(len(tags), 'tag')} [{k.tags}]")
        if k.roles:
            parts.append(f"{_count(len(placed), 'placement')} by {', '.join(k.roles)}")
        click.echo(f"{k.name}: {len(entities)} {', '.join(parts)}")
        idle = [e for e in entities if not m.placements(k.name, e.name)] if k.roles else []
        if unsaid := [e.name for e in idle if all(e[r] is None for r in k.roles)]:
            notes = [*notes, f"{k.name}: given no place, though the tool may have a default: {', '.join(unsaid)}"]
        if empty := [e.name for e in idle if e.name not in unsaid]:
            notes = [*notes, f"{k.name}: selects no place: {', '.join(empty)}"]
    if m.settings:
        click.echo(f"left to the tool: {', '.join(sorted(m.settings))}")
    for n in notes:
        click.echo(f"note: {n}")
    click.echo(f"ok, with {_count(len(m.warnings), 'warning')}" if m.warnings else "ok")


# ---- tree


def _tag_label(t: Tag, size: int) -> str:
    gives = [f"{key} = {v!r}" for key, v in t.values.items()] + [f"unset {key}" for key in t.unset]
    return f"{t.name} ({size}){f'  {', '.join(gives)}' if gives else ''}"


def _branches(m: Model, kind: str, tags_only: bool) -> Iterator[str]:
    tags, entities = m.tags(kind), m.entities(kind)
    size = {t.name: sum(t.name in e.tags for e in entities) for t in tags}

    def below(t: Tag, indent: str) -> Iterator[str]:
        inner: list[Tag | Entity] = [x for x in tags if t.name in x.implies]
        if not tags_only:
            inner += [e for e in entities if e.tags.get(t.name) == (t.name,)]  # given it directly
        for n, x in enumerate(inner, 1):
            last = n == len(inner)
            branch = indent + ("└── " if last else "├── ")
            if isinstance(x, Tag):
                yield branch + _tag_label(x, size[x.name])
                yield from below(x, indent + ("    " if last else "│   "))
            else:
                yield branch + x.name

    for t in tags:
        if not t.implies:
            yield _tag_label(t, size[t.name])
            yield from below(t, "")
    if not tags_only and (rest := [e.name for e in entities if not e.tags]):
        yield f"no tags: {', '.join(rest)}"


@_command
@_kind
@click.option("-t", "--tags-only", is_flag=True, help="Leave out the entities.")
def tree(m: Model, kind: str | None, tags_only: bool):
    """Show the hierarchy of tags, or sets, and what is in each.

    A tag holds the tags that imply it and the entities that are given it, so
    one may show up in several places.  (N) counts all the entities that have
    the tag, and is followed by any values the tag gives.
    """
    shown = [k for k in _kinds(m, kind) if m.tags(k.name)]
    for n, k in enumerate(shown):
        click.echo(f"{'\n' if n else ''}# {k.name}, by [{k.tags}]")
        for line in _branches(m, k.name, tags_only):
            click.echo(line)
    if not shown:
        click.echo("no tags", err=True)


# ---- expand


@_command
@_kind
@click.option("-m", "--match", metavar="SELECTOR", help='Only what this selects, as in "home+!laptop"; needs --kind.')
def expand(m: Model, kind: str | None, match: str | None):
    """Show each entity with all its tags and values, and what gave them.

    "laptop > seat" means that the tag laptop, which it is given, implies seat.
    Values are those before any [[override]]; for one place, use why.
    """
    if match and not kind:
        raise click.UsageError("--match needs --kind")
    for k in _kinds(m, kind):
        for e in m.select(k.name, match) if match else m.entities(k.name):
            click.echo(k.label(e.name))
            if e.tags:
                click.echo(f"  tags: {', '.join(' > '.join(how) for how in e.tags.values())}")
            for key, origin in e.origins.items():
                click.echo(f"  {key} = {e[key]!r}  ({origin})")
            for key in k.computed:
                click.echo(f"  {key} = {e[key]!r}  (computed)")


# ---- places and why


def _host_named(m: Model, name: str | None) -> Entity | None:
    if name is None:
        return None
    if "hosts" not in m.schema.kinds:
        raise TeliError("--host needs a file with [hosts]")
    return hosts.find(m, name)


def _is_at(k: Kind, p: Placement, host: Entity | None) -> bool:
    return host is None or any(p.at[r] is host for r in k.roles)


@_command
@_kind
@_host
def places(m: Model, kind: str | None, host: str | None):
    """Show what is where, after all of the rules.

    "not said" is for what no table gives a place; the tool may have a default.
    """
    here = _host_named(m, host)
    for k in _kinds(m, kind):
        if not k.roles:
            continue
        click.echo(f"# {k.name}: {' > '.join(k.roles)}")
        for e in m.entities(k.name):
            at = [" > ".join(map(str, p.at.values())) for p in m.placements(k.name, e.name)
                  if p.present and _is_at(k, p, here)]  # fmt: skip
            if at or not here:
                unsaid = not m.placements(k.name, e.name) and all(e[r] is None for r in k.roles)
                click.echo(f"{e.name}: {', '.join(at) or ('not said' if unsaid else 'nowhere')}")


@_command
@click.argument("name")
@_kind
@_host
def why(m: Model, name: str, kind: str | None, host: str | None):
    """Say why NAME is where it is, and has the values it has."""
    here = _host_named(m, host)
    found = [k for k in _kinds(m, kind) if any(e.name == name for e in m.entities(k.name))]
    if not found:
        raise TeliError(f"no {name!r} in {kind or 'any of ' + ', '.join(m.schema.kinds)}")
    for k in found:
        roles = [r for r, x in k.roles.items() if x.kind == "hosts"] if here else []
        if not roles:
            click.echo(f"# {k.name}\n{m.why(k.name, name)}")
        for r in roles:
            click.echo(f"# {k.name}, {r} = {here}\n{m.why(k.name, name, **{r: here})}")
