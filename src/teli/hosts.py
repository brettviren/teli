"""The hosts file, ~/.config/hosts.toml: my accounts and their tags, for every tool.

As in ~/.ssh/config, an entry is a name for one account on one machine; two
accounts on a machine are two entries.  See examples/hosts.toml.
"""

from __future__ import annotations

import os
import pwd
import socket
from pathlib import Path

from teli.errors import TeliError
from teli.model import Entity, Model
from teli.schema import Field, Kind

ENV_FILE = "HOSTS_CONFIG"
ENV_HOST = "TELI_HOST"


def _destination(v: dict) -> str:
    """What to pass to ``ssh`` to reach the account."""
    machine = v["hostname"] or v["name"]
    return v["ssh"] or (f"{v['account']}@{machine}" if v["account"] else machine)


def _check(hosts: list[Entity]) -> str | None:
    seen: dict[tuple, str] = {}
    for h in hosts:
        if (other := seen.setdefault((h["hostname"] or h.name, h["account"]), h.name)) != h.name:
            return f"{other} and {h.name} are the same account on the same machine"
    return None


HOSTS = Kind(
    "hosts",
    fields={
        "hostname": str,  # the machine, if it is not the entry's name
        "account": str,  # login name; without one, ssh decides
        "ssh": str,  # full ssh destination, if not ACCOUNT@HOSTNAME
        "aliases": Field(list, []),  # other names for this entry
        "id": int,  # a number for tools that need one
    },
    tags="tags",
    defaults="defaults",
    computed={"destination": _destination},
    names=r"[A-Za-z0-9_-]+",
    check=_check,
)


def default_path() -> Path:
    if p := os.environ.get(ENV_FILE):
        return Path(p).expanduser()
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hosts.toml"


def find(model: Model, name: str | None = None) -> Entity:
    """An entry by name or alias; by default $TELI_HOST, or else the one for this machine and login."""
    hosts = model.entities("hosts")
    if name := name or os.environ.get(ENV_HOST):
        for h in hosts:
            if name == h.name or name in h["aliases"]:
                return h
        raise TeliError(f"no host {name!r} in the hosts file")
    machine, login = socket.gethostname().split(".")[0], pwd.getpwuid(os.getuid()).pw_name
    here = [h for h in hosts if machine in {n.split(".")[0] for n in (h["hostname"] or h.name, *h["aliases"])}]
    for account in (login, None):  # an entry with no account fits any login
        for h in here:
            if h["account"] == account:
                return h
    raise TeliError(f"{login} on {machine} is not in the hosts file; add it, or set {ENV_HOST}")
