"""TOML Entity Language Interpreter: tags, selectors and rules over plain TOML.

A tool declares its kinds of entity in a :class:`Schema`, loads its files with
it, and asks the resulting :class:`Model` what holds for a host, and why.  See
docs/initial-design.md for the language and examples/ for whole configs.
"""

from teli.errors import TeliError
from teli.model import Entity, Model, Placement
from teli.save import save
from teli.schema import Field, Kind, Role, Schema
from teli.select import Selector
from teli.template import fill

__all__ = ["Entity", "Field", "Kind", "Model", "Placement", "Role", "Schema", "Selector", "TeliError", "fill", "save"]
