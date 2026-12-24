from pathlib import Path

import pytest
import schemas
from click.testing import CliRunner

from teli.cli import cli
from teli.infer import infer
from teli.load import read

EXAMPLES = Path(schemas.__file__).parent
HOSTS = EXAMPLES / "hosts.toml"
SCHEMAS = EXAMPLES / "schemas.py"

FLEET = """
[tags]
laptop.tags = ["seat"]
work.account = "bviren"
[hosts.hokum]
tags = ["laptop"]
aliases = ["hk"]
[hosts.wcgpu0]
tags = ["work"]
"""


def run(*args, code=0):
    r = CliRunner().invoke(cli, [str(a) for a in args])
    assert r.exit_code == code, r.output
    return r.output


@pytest.fixture
def files(tmp_path):
    def files(text, hosts=FLEET):
        (tmp_path / "hosts.toml").write_text(hosts)
        (tmp_path / "c.toml").write_text(text)
        return tmp_path / "hosts.toml", tmp_path / "c.toml"

    return files


def placed(m, kind):
    return {(p.name, *map(str, p.at.values())) for p in m.items(kind)}


@pytest.mark.parametrize("tool", schemas.TOOLS)
def test_inferred_schema_places_as_the_declared_one(tool):
    paths = [HOSTS, EXAMPLES / f"{tool}.toml"]
    declared = schemas.load(tool)
    inferred = infer({str(p): read(p) for p in paths}).schema.load(*paths)
    assert set(inferred.schema.kinds) == set(declared.schema.kinds)
    for name, k in declared.schema.kinds.items():
        assert {t.name: t.implies for t in inferred.tags(name)} == {t.name: t.implies for t in declared.tags(name)}
        assert {e.name: e.tags for e in inferred.entities(name)} == {e.name: e.tags for e in declared.entities(name)}
        want = placed(declared, name)
        if name == "services":  # "*" is a default in dee's code, which no file shows
            want = {p for p in want if p[0] == "agentsview"}
        assert placed(inferred, name) == want
        for p, q in zip(inferred.items(name), declared.items(name), strict=False) if name != "services" else ():
            assert {f: p[f] for f in p.origins} == {f: q[f] for f in q.origins}
        assert set(inferred.schema.kinds[name].roles) == set(k.roles)


def test_all_the_examples_at_once():
    out = run("check", *sorted(EXAMPLES.glob("*.toml")))
    assert "packages: 52 [package], 4 tags [sets], 364 placements by on" in out
    assert "product: 4 [product], 42 placements by host, repo" in out
    assert "no table declares mise, pypi" in out and out.endswith("ok\n")


@pytest.mark.parametrize("tool", schemas.TOOLS)
def test_check_with_declared_schema(tool):
    out = run("check", "-s", f"{SCHEMAS}:{tool.upper()}", HOSTS, EXAMPLES / f"{tool}.toml")
    assert "note:" not in out and out.endswith("ok\n")


def test_tree(files):
    out = run("tree", *files("""
        [sources.mine]
        [sets]
        core = ["mine:per"]
        apps = ["core", "mine:dee"]
        [[assign]]
        on = "*"
        packages = ["apps", "mine:loose"]
        """))  # fmt: skip
    assert out == """\
# hosts, by [tags]
work (1)  account = 'bviren'
└── wcgpu0
seat (1)
└── laptop (1)
    └── hokum

# packages, by [sets]
apps (2)
├── core (1)
│   └── per
└── dee
no tags: loose
"""


def test_tree_tags_only_of_one_kind():
    out = run("tree", "-t", "-k", "packages", HOSTS, EXAMPLES / "per.toml")
    assert out == "# packages, by [sets]\napps (26)\n└── core (7)\nforks (1)\nmise (25)\n"


def test_expand(files):
    hosts, c = files("")
    out = run("expand", "-k", "hosts", "-m", "seat", hosts, c)
    assert "[hosts.hokum]\n  tags: laptop, laptop > seat\n" in out and "wcgpu0" not in out
    out = run("expand", hosts)
    assert f"account = 'bviren'  ({hosts}: [tags] work)" in out and "destination = 'bviren@wcgpu0'" in out
    run("expand", "-m", "seat", hosts, code=2)


UNITS = """
[units.a]
on = "seat"
[units.b]
on = ["work", "seat"]
keep = "x"
[links.l]
from = "seat"
to = "work"
[[override]]
on = "work"
units = ["b"]
keep = "y"
"""


def test_places_and_why(files):
    paths = files(UNITS)
    assert run("places", *paths) == "# units: on\na: hokum\nb: hokum, wcgpu0\n# links: from > to\nl: hokum > wcgpu0\n"
    assert run("places", "-H", "wcgpu0", *paths) == "# units: on\nb: wcgpu0\n# links: from > to\nl: hokum > wcgpu0\n"
    assert "a: hokum" in run("places", "-H", "hk", *paths)
    out = run("places", *files('[units.a]\non = "!*"\n[units.b]\nkeep = "x"'))
    assert "a: nowhere\nb: not said\n" in out
    paths = files(UNITS)
    out = run("why", "b", "-H", "wcgpu0", *paths)
    assert "b at on=wcgpu0: present" in out and "keep = 'y'" in out and "override #1" in out
    assert "no 'zz' in any of" in run("why", "zz", *paths, code=1)
    assert "no kind 'zz'" in run("places", "-k", "zz", *paths, code=2)


@pytest.mark.parametrize(
    "text, says",
    [
        ('[units.a]\non = "saet"', "saet: not a name or tag in hosts"),
        ('[links.a]\nfrom = "seat"\nto = "wrok"\n[links.b]\nfrom = "seat"\nto = "work"', "wrok: not a name or tag"),
        ('[sets]\na = ["b"]\nb = ["a"]\n[[assign]]\non = "*"\npackages = ["a"]', "implies itself"),
        ('[sets]\na = ["zz"]\n[[assign]]\non = "*"\npackages = ["a"]', "zz: no such name or tag"),
        ('[units.a]\non = "*"\n[[assign]]\non = "*"\nunits = ["zz"]', "zz: no such name"),
        ("[units", "c.toml: "),
        ('[[assign]]\non = "*"', "assign #1: needs a list"),
    ],
)
def test_errors(files, text, says):
    out = run("check", *files(text), code=1)
    assert says in out and "Traceback" not in out


def test_hosts_file_is_needed(files):
    assert "give the hosts file too" in run("check", files(UNITS)[1], code=1)


def test_unknown_key_only_warns_in_the_hosts_file(files):
    hosts, c = files('[product.p]\nhost = "*"\nrepo = ["r"]\npth = "x"', FLEET + "shiny = 1\n")
    assert "warning: " in run("check", hosts, c)
    out = run("check", "-s", f"{SCHEMAS}:CLONES", hosts, c, code=1)
    assert "unknown keys pth" in out


def test_list_role_and_template(files):
    paths = files("""
        [product.p]
        host = "*"
        repo = ["r", "s"]
        path = "{host.destination}:{repo}"
        other = "{repo}/{nope}"
        [[exclude]]
        host = "work"
        repo = "s"
        product = ["p"]
        [[override]]
        host = "seat"
        product = ["p"]
        extra.add = ["z"]
        """)
    assert "other is not filled in, as nothing gives nope" in run("check", *paths)
    assert run("places", *paths).endswith("p: hokum > r, hokum > s, wcgpu0 > r\n")
    out = run("why", "p", *paths)
    assert "path = 'bviren@wcgpu0:r'" in out and "extra = ['z']" in out


def test_what_no_schema_could_declare_is_left_alone(files):
    out = run("check", *files('[units.a]\non = "*"\n[odd.x]\nunits = "a"\n[other.y]\nname = "n"'))
    assert "[odd]: left alone, as units" in out and "[other]: left alone, as name" in out
    assert "left to the tool: odd, other" in out


@pytest.mark.parametrize("spec, says", [("", "several schemas"), (":NO", "no schema NO"), ("x", "Error")])
def test_bad_schema(spec, says):
    assert says in run("check", "-s", f"{SCHEMAS}{spec}", HOSTS, code=2)
