# TELI - TOML Entity Language Interpreter

A semantic layer over standard TOML, as a small Python library.

## Why

The per, dee and clones packages each have a TOML file that says "these things,
on those hosts".  Each has grown its own version of the same few concepts, as
plain TOML has none of them:

| concept | per | dee | clones |
|---|---|---|---|
| host and account inventory | `hosts.toml` | `[hosts]` | `[accounts]` |
| choosing hosts | `on = "home+!yobox"` | `on`, `from`, `to` | account lists |
| named, nested groups | `@set` | tags | named account list |
| templates | `{name}`, `{repo}` | `{port}`, `{dir}` | `{account}`, `{repo}` |
| generated entries | `mine:NAME` in a set | tunnel per (from, to) | accounts x repos |
| defaults | `[defaults]` | per key, in code | |
| exceptions | `except`, `[[exclude]]` | `!host` | cannot remove one |
| "why is this so?" | `per why` | | |

The files stay ordinary TOML.  What is shared is the *meaning* of some shapes in
them, and the code that gives it.

mygits is left out.  It finds its repositories by scanning rather than declaring
them, and its policy goes by globs of owner/name.

## The two decisions

**Presence is separate from values.**  "Package X is on host Y" and "X's version
there is 3.3" merge in opposite ways, so different tables say them.

| | presence | values |
|---|---|---|
| says | what is where | what a field is |
| given by | an entity's roles, `[[assign]]` | the entity, its tags, defaults, `[[override]]` |
| from several places | adds up | must agree, or one must outrank the other |
| taken away by | `[[exclude]]`, always | nothing: give another value |

**Conflicts are errors.**  Where two things that do not outrank each other give
different values, loading fails and names both.  Nothing depends on the order of
tables, which TOML does not define, or on which selector looks more specific.

## The concepts

1. **Entity**: a named table of a declared kind, `[KIND.NAME]`: a host, a
   package, a unit, a tunnel.
2. **Tag**: a label on the entities of one kind.  Tags may imply tags, and give
   values.  A per set is a tag of packages, written by member.
3. **Selector**: `a+b`, `!a`, `a, b`, `*` over the names and tags of one kind.
4. **Role**: what an entity ranges over: a selector over a kind, or a list of
   strings.  A unit has one (`on`), a tunnel two (`from`, `to`), and a clones
   product is each host x each repo.
5. **Placement**: an entity at one choice for each of its roles.  This is what a
   tool asks for, and what has final values.
6. **Rule**: `[[assign]]` and `[[exclude]]` for presence, `[[override]]` for values.
7. **Template**: a string with `{field}`, `{role}` or `{role.field}`.
8. **Reference**: a field that names an entity, checked when loaded.
9. **Provenance**: every presence and value knows the file and table it came from.

## The language

### Tags

```toml
[tags]                                  # hosts.toml: tags of hosts
laptop.tags = ["seat"]                  # whatever is tagged laptop is also tagged seat
work.account = "bviren"                 # a value for whatever has the tag

[sets]                                  # per: tags of packages, by member
core = ["mine:per", "mine:dee"]         # short for core.members = [...]
apps = ["core", "mine:orgface"]         # so core implies apps
```

- Each kind has its own table of tags, which the tool names.
- `mine:per` in a list declares the package `per` with `source = "mine"`, as most
  packages need no table of their own.
- **A name can not also be a tag of its kind**, as `!tools` would then be
  ambiguous.  Rename the tag: names often come from elsewhere, but tags are ours.
- No rule can add a tag, so `!tag` never depends on the order of evaluation.

### Values

From strongest to weakest:

1. `[[override]]` tables that match the entity and the place,
2. the entity's own table,
3. its tags; a tag beats those it implies, at any distance,
4. the kind's defaults table,
5. the default in the code.

```toml
[defaults]
account = "bv"

[tags]
work.account = "bviren"
gpu.account = "data"
cluster.tags = ["work", "gpu"]
cluster.account = "svc"                 # fine: cluster implies both, so it wins

[hosts.wcgpu0]
tags = ["work", "gpu"]                  # error: "bviren" or "data"?
# account = "bviren"                    # either say it here, or use cluster
```

A list replaces a list.  Whether it adds instead is not in the field's
declaration, as whoever reads the TOML can not see that.  The file says it, and
only an override can:

```toml
[package.myweb]
with = ["datalad", "git-annex"]

[[override]]
on = "gpu"
packages = ["myweb"]
with.add = ["cupy"]                     # `with = [...]` would replace
```

Two overrides that set a field differently at the same place are an error.  Make
their selectors exclude each other: `on = "gpu"` and `on = "work+!gpu"`.

### Unsetting

`unset` lists the fields to treat as if no table gave them.  What is left is the
default in the code, often "not set".

```toml
[defaults]
account = "bv"

[hosts.hokum]                           # bv@hokum

[hosts.jump]
unset = ["account"]                     # just "jump": ssh's config picks the login
```

- It is a key as TOML has no null, and any value to stand for one (`""`, `false`,
  `"NULL"`) may be a real value of some field.  Leaving that to each tool would
  not help: teli has to know, to stop looking at weaker tables.
- It goes where a value could: in an entity, a tag or an `[[override]]`, with the
  same precedence.  So if one tag sets a field and another unsets it, that is a
  conflict.
- A tool never sees it, only a field without a value, which it must handle anyway.
  `why` says `account = None  (unset by hosts.toml: [hosts.jump])`.
- It is about values.  For presence there is `[[exclude]]`.

### Presence

An entity gives its own roles, or `[[assign]]` tables place it, if its kind allows:

```toml
[units.arbtt]
on = "haiku, heather"

[[assign]]
on = "home"
packages = ["apps"]
except = ["wirecell"]                   # limits this assignment only

[[exclude]]
on = "home+!haiku"                      # beats every assignment; narrow it for an exception
packages = ["wget-spider"]
```

- `*` means every *declared* host.  An account that is not in `hosts.toml` gets
  nothing, and asking about it is an error.  A tool must not guess for it.
- An entity is never paired with itself: a tunnel from "home" to "home" makes no
  link from haiku to haiku.
- An `[[exclude]]` or `[[override]]` that applies to nothing gives a warning.

### Roles and templates

```toml
[product.githubdev]
host = "*"
repo = ["tools", "clones"]
path = "{host.destination}:dev/{repo}"
```

A tool says which fields are templates.  All other strings are left alone, so
dee's port expressions, `{socket}` and systemd's `%h` stay dee's to fill in.

### Files

A schema loads a tool's own files and shared ones as one model.  An unknown key
is an error in a tool's own file, but only a warning in a shared one: vcsh brings
a new `hosts.toml` to every account at once, before the tools that know its new
keys.  Otherwise per could lock itself out of its own upgrade.

Everything is checked on loading, for every declared host.  A mistake about yobox
shows up on hokum.

A file is written back by editing its own text, never values from a model, as
those have tags and defaults mixed in.  `teli.save` checks the new text and then
replaces the file in one step.

### Where to stop

No conditionals, loops, functions or arithmetic (dee's port expressions stay
dee's).  A file that needs those should be generated.  Actions are not in it
either: per's `[[remove]]` says to uninstall something, so it stays in per.

## The library

```python
schema = Schema(
    HOSTS,                              # from teli.hosts, the same for every tool
    Kind("sources", fields={"url": str, ...}),
    Kind("packages", table="package", tags="sets", roles={"on": "hosts"}, assignable=True,
         inline="source", fields={"source": Field(ref="sources"), "extras": Field(list, []), ...}),
    settings=("nag_days", "remove"),    # keys that per reads by itself
)
m = schema.load("per/config.toml", shared=["hosts.toml"])
m.items("packages", on=find(m))         # placements on this host, with final values
m.why("packages", "orgface", on="wcgpu0")
```

- A schema is only names, simple types, choices and references.  What a value
  means, such as which keys go with per's build backend, stays in the tool.
- `teli.hosts` has the schema of the hosts file and finds this account's entry,
  or the one in `$TELI_HOST`.
- Provenance is the file and table, such as `per.toml: assign #2`, with no line
  numbers.  The parsers are why: `tomllib` returns plain dicts, and while it
  tracks its position to report syntax errors, it does not keep it; tomlkit does
  not give it either.  If wanted, a small scan of the text could find the line of
  each table.  It has to skip strings, as dee's drop-ins have lines like `[Unit]`.

## The command

`teli` takes any files of the language.  A schema is Python code in some tool,
often in an environment of its own, so by default `teli.infer` makes one from the
files: which tables hold entities, which hold tags of what, and which keys are
roles or references.  It goes by shape, by how names are used, and by the custom
that `on`, `from`, `to`, `where` and `host` select hosts.  All fields are allowed,
and `teli check` notes what had to be assumed.  `--schema` uses a tool's own
schema instead.  Tools should not use an inferred schema: a new table can change
how the others are read.

## The examples

`examples/` has the hosts file and the configs of per, dee and clones in this
form, and `schemas.py` to read them.  What changed:

| tool | before | now |
|---|---|---|
| hosts | `account` in each work host | `work.account = "bviren"` |
| per | set `tools`, also the name of a package | set `apps` |
| per | `@core`; `sets` and `packages` in a rule | one list, `packages` |
| per | `source` is a source or a requirement | `source` or `requirement` |
| dee | `[hosts]` | `hosts.toml` |
| dee | the same keys in several units | `[unit_tags]` |
| dee | `[overrides.HOST.UNIT]` | `[[override]]` with `host_dropin` |
| dee | `[foreign.NAME]` with `units` | `[tools.NAME]` with `active` |
| dee | `[web.services.NAME]` | `[services.NAME]` |
| dee | `[web.instances.HOST.SERVICE]` | `[instances.NAME]`, with roles `on` and `service` |
| clones | `accounts` and `repos` | roles `host` and `repo` |
| clones | `{account}`, meaning ACCOUNT@HOST | `{host.destination}` |

## What exists already

- **CUE, Nickel, Dhall, Jsonnet**: real configuration languages with schemas or
  functions.  Stronger, but they replace TOML and know nothing of hosts or tags.
- **Ansible inventories**: nested groups of hosts with variables; the closest to
  `hosts.toml`.  Their precedence rules are the example of what to avoid.
- **The Nix module system**: typed options, merging declared per option, and
  provenance.

None gives "plain TOML, plus tags, selectors and why" as a small library.

## Steps

1. **Done:** the library and the examples.
2. **Done: clones.**  It gains `hosts.toml`, selectors and exceptions, and needed
   no change here.
3. **Done: dee.**  `[hosts]` goes, and
   with it `hal`, which is retired.  `hosts.toml` gives every host an account,
   where dee let ssh pick one, so dee uses `bv@haiku` for `haiku`.  A host that
   needs ssh's choice can unset it.  Nothing changed here: a builtin entity (its
   `files` service) is changed by `[[override]]`, not by a table of that name.
   Switch each account's config when its dee is upgraded, as neither version
   reads the other's format.
4. **Done: per.**  teli replaces its
   `hosts.py` and `select.py`, and the sets and rules in `config.py`.  Its backend
   rules stay.  An account that is not in `hosts.toml` used to get what is assigned
   to `*`; it now gets nothing, as intended.  per then refuses to act there, as
   "nothing is wanted" would otherwise uninstall all that it had installed.
   Nothing changed here.
5. **Done, on dots' branch `teli`, not yet merged: dots, in part.**  It takes hosts
   and selectors from here, with `HOSTS` as the only kind and `node` as a setting.
   Its nodes are steps with an order, options by kind and sources with selectors of
   their own, so they stay in dots.

A port has to make a tool's own code shorter.  If one does not, stop there.
