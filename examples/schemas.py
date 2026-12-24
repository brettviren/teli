"""What per, dee and clones would declare to read the examples here.

Show what a host gets, or why:

    uv run python examples/schemas.py haiku
    uv run python examples/schemas.py haiku packages orgface
"""

import sys
from pathlib import Path

from teli import Field, Kind, Role, Schema, TeliError
from teli.hosts import HOSTS, find

HERE = Path(__file__).parent

PER = Schema(
    HOSTS,
    Kind(
        "sources",
        fields={
            "backend": Field(default="uv", choices=("uv", "mise", "git", "build")),
            "url": str,
            "dev": object,  # a path, or whether to use a clone at all
            "path": str,
            "build": str,
            "upstream": str,
        },
        builtin={"pypi": {"dev": False}, "mise": {"backend": "mise", "dev": False}},
    ),
    Kind(
        "packages",
        table="package",
        tags="sets",
        roles={"on": "hosts"},
        assignable=True,
        inline="source",
        fields={
            "source": Field(ref="sources"),
            "requirement": str,
            "repo": str,
            "tag": str,
            "dev": object,
            "extras": Field(list, []),
            "with": Field(list, []),
            "python": str,
            "version": Field(default="latest"),
            "options": Field(dict, {}),
            "path": str,
            "build": str,
            "upstream": str,
            "bin": str,
        },
    ),
    settings=("dev", "nag_days", "remove"),
)

KEEP = ("always", "session", "manual")
DEE = Schema(
    HOSTS,
    Kind(
        "units",
        tags="unit_tags",
        roles={"on": "hosts"},
        fields={
            "unit": str,
            "keep": Field(default="always", choices=(*KEEP, "masked")),
            "on_change": Field(default="none", choices=("none", "reload", "restart", "defer")),
            "dropin": str,
            "host_dropin": str,
            "watch": Field(list, []),
        },
    ),
    Kind("tools", roles={"on": "hosts"}, fields={"active": list, "start": str, "stop": str}),
    Kind(
        "tunnels",
        roles={"from": "hosts", "to": "hosts"},
        fields={
            "description": str,
            "keep": Field(default="manual", choices=KEEP),
            "local": Field(list, []),
            "remote": Field(list, []),
            "dynamic": Field(list, []),
            "vars": Field(dict, {}),
            "reclaim": Field(bool, True),
            "ssh_options": Field(list, []),
            "alias": dict,
        },
    ),
    Kind(
        "services",
        roles={"on": Role("hosts", default="*")},
        fields={
            "command": Field(list, []),
            "connect": str,
            "listen": Field(default="unix", choices=("unix", "tcp")),
            "marker": str,
            "singleton": Field(bool, False),
            "rewrite_host": Field(bool, False),
            "env": Field(dict, {}),
            "start_timeout": Field(float, 20.0),
            "autostart": Field(bool, True),
        },
    ),
    Kind("instances", roles={"on": "hosts", "service": "services"}, fields={"dir": str}),
    settings=("foreign", "notify", "tun", "web"),
)

CLONES = Schema(
    HOSTS,
    Kind(
        "product",
        roles={"host": "hosts", "repo": list},
        fields={"remote": Field(template=True), "path": Field(template=True)},
    ),
)

TOOLS = {"per": PER, "dee": DEE, "clones": CLONES}


def load(tool: str):
    return TOOLS[tool].load(HERE / f"{tool}.toml", shared=[HERE / "hosts.toml"])


def main(host: str, kind: str = "", name: str = "") -> None:
    for tool in TOOLS:
        m = load(tool)
        here = find(m, host)
        for k in TOOLS[tool].kinds.values():
            for role, r in k.roles.items():
                if r.kind != "hosts" or kind not in ("", k.name):
                    continue
                if name:
                    print(m.why(k.name, name, **{role: here}))
                    continue
                print(f"{tool} {k.name}, {role} = {here}:")
                for p in m.items(k.name, **{role: here}):
                    print(f"  {p.name}", *(f"{r}={x}" for r, x in p.at.items() if r != role))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except TeliError as e:
        sys.exit(str(e))
