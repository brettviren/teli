import pytest

from teli import Field, Kind, Schema, TeliError
from teli.hosts import HOSTS

SCHEMA = Schema(
    HOSTS,
    Kind("sources", fields={"url": str}, builtin={"pypi": {}}),
    Kind(
        "packages",
        table="package",
        tags="sets",
        roles={"on": "hosts"},
        assignable=True,
        inline="source",
        fields={"source": Field(ref="sources"), "version": str, "extras": Field(list, []), "n": Field(int, 1)},
    ),
    Kind("units", tags="unit_tags", roles={"on": "hosts"}, fields={"keep": Field(choices=("always", "session"))}),
    Kind("tunnels", roles={"from": "hosts", "to": "hosts"}, fields={"port": int}),
    Kind("clones", roles={"host": "hosts", "repo": list}, fields={"path": Field(template=True), "root": str}),
    settings=("nag_days",),
)

FLEET = """
[defaults]
account = "bv"
[tags]
laptop.tags = ["seat"]
work.account = "bviren"
[hosts.hokum]
tags = ["home", "laptop"]
[hosts.haiku]
tags = ["home", "seat"]
[hosts.yobox]
tags = ["home"]
[hosts.wcgpu0]
tags = ["work", "gpu"]
"""


@pytest.fixture
def load(tmp_path):
    def load(text="", hosts=FLEET):
        return SCHEMA.load("c.toml", shared=["h.toml"], texts={"c.toml": text, "h.toml": hosts})

    return load


def on(m, kind, **at):
    return [p.name for p in m.items(kind, **at)]


def hosts_of(m, kind, name, role="on"):
    return [str(p.at[role]) for p in m.placements(kind, name) if p.present]


# ---- values


def test_own_beats_tags_beat_defaults(load):
    m = load(hosts=FLEET + '[hosts.hal]\ntags = ["work"]\naccount = "me"\nhostname = "h.example.org"\n')
    assert [m.entity("hosts", h)["destination"] for h in ("haiku", "wcgpu0", "hal")] == [
        "bv@haiku", "bviren@wcgpu0", "me@h.example.org"]  # fmt: skip
    assert m.entity("hosts", "wcgpu0").origins["account"] == "h.toml: [tags] work"
    assert "account = 'me'  (h.toml: [hosts.hal])" in m.why("hosts", "hal")


def test_tags_that_disagree_are_an_error_that_names_both(load):
    clash = FLEET.replace("[hosts.hokum]", 'gpu.account = "data"\n[hosts.hokum]')
    with pytest.raises(TeliError) as e:
        load(hosts=clash)
    for part in ("[hosts.wcgpu0]", "'bviren' by h.toml: [tags] work", "'data' by h.toml: [tags] gpu"):
        assert part in str(e.value)
    assert load(hosts=clash.replace('"data"', '"bviren"')).entity("hosts", "wcgpu0")["account"] == "bviren"
    m = load(hosts=clash + 'account = "x"\n')  # the entity's own value settles it
    assert m.entity("hosts", "wcgpu0")["account"] == "x"


@pytest.mark.parametrize("order", [("work", "gpu", "both"), ("both", "gpu", "work")])
def test_a_tag_beats_those_it_implies_however_far_and_in_any_order(load, order):
    m = load(
        hosts=f"""
[tags]
work.account = "a"
gpu.account = "b"
between.tags = ["work", "gpu"]
both.tags = ["between"]
both.account = "c"
[hosts.x]
tags = {list(order)}
"""
    )
    assert m.entity("hosts", "x")["account"] == "c"


def test_unset_is_as_if_no_table_gave_a_value(load):
    hal = FLEET + '[hosts.hal]\ntags = ["work"]\nunset = ["account"]\n'
    m = load(hosts=hal)  # beats both the tag and [defaults]
    assert m.entity("hosts", "hal")["account"] is None and m.entity("hosts", "hal")["destination"] == "hal"
    assert "account = None  (unset by h.toml: [hosts.hal])" in m.why("hosts", "hal")
    m = load(hosts=hal.replace("work.account", "work.unset = ['id']\nwork.account"))
    assert m.entity("hosts", "wcgpu0")["account"] == "bviren"

    by_tag = FLEET.replace("[hosts.hokum]", 'gpu.unset = ["account"]\n[hosts.hokum]')
    with pytest.raises(TeliError, match=r"account is 'bviren' by .* work but unset by .* gpu"):
        load(hosts=by_tag)
    m = load(hosts=by_tag.replace('["work", "gpu"]', '["gpu"]'))
    assert m.entity("hosts", "wcgpu0")["account"] is None


def test_an_override_can_unset(load):
    text = """
[package.a]
version = "1"
extras = ["x"]
n = 5
[[assign]]
on = "*"
packages = ["a"]
[[override]]
on = "seat"
packages = ["a"]
unset = ["version", "extras", "n"]
[[override]]
on = "haiku"
packages = ["a"]
extras.add = ["y"]
"""
    got = {str(p.at["on"]): (p["version"], p["extras"], p["n"]) for p in load(text).items("packages")}
    assert got["yobox"] == ("1", ["x"], 5)
    assert got["hokum"] == (None, [], 1) and got["haiku"] == (None, ["y"], 1)  # back to what the code says
    with pytest.raises(TeliError, match="version is unset by .*#1 but '2' by .*#2"):
        load(text.replace('extras.add = ["y"]', 'version = "2"'))


# ---- presence

PACKAGES = """
[sources.mine]
url = "u"
[sets]
core = ["mine:per", "mine:dee"]
apps = ["core", "mine:spider", "beets"]
[package.beets]
version = "1"
"""


def test_assignments_add_up_and_except_is_local_to_one(load):
    m = load(
        PACKAGES
        + """
[[assign]]
on = "*"
packages = ["core"]
[[assign]]
on = "seat"
packages = ["apps", "pypi:a:b/c"]
except = ["core", "beets"]
[[assign]]
on = "hokum"
packages = ["beets"]
"""
    )
    assert on(m, "packages", on="wcgpu0") == ["per", "dee"]
    assert on(m, "packages", on="haiku") == ["per", "dee", "spider", "a:b/c"]
    assert set(on(m, "packages", on="hokum")) == {"beets", "per", "dee", "spider", "a:b/c"}
    assert m.items("packages", on="haiku")[0]["source"] == "mine"


def test_exclusion_always_wins(load):
    m = load(
        PACKAGES
        + """
[[exclude]]
on = "home+!haiku"
packages = ["spider"]
[[assign]]
on = "*"
packages = ["apps", "spider"]
"""
    )
    assert hosts_of(m, "packages", "spider") == ["haiku", "wcgpu0"]
    why = m.why("packages", "spider", on="hokum")
    assert "absent" in why and "excluded by" in why
    assert 'c.toml: assign #1 on = "*"' in why and 'c.toml: exclude #1 on = "home+!haiku"' in why
    assert "> apps > core" in m.why("packages", "per", on="hokum")
    assert "nothing gives it to on=hokum" in load(PACKAGES).why("packages", "per", on="hokum")


def test_an_entity_places_itself_or_is_assigned(load):
    m = load('[package.a]\non = "gpu"\n[package.b]\n[[assign]]\non = "haiku"\npackages = ["a"]\n')
    assert hosts_of(m, "packages", "a") == ["wcgpu0", "haiku"] and hosts_of(m, "packages", "b") == []


def test_only_declared_hosts_count(load):
    m = load('[units.u]\non = "*"\n')
    assert len(m.items("units")) == 4
    with pytest.raises(TeliError, match="no 'stranger' in hosts"):
        m.items("units", on="stranger")


def test_a_tag_can_give_a_role(load):
    m = load('[unit_tags.g]\non = "seat"\nkeep = "session"\n[units.u]\ntags = ["g"]\n[units.v]\ntags=["g"]\non="gpu"\n')
    assert hosts_of(m, "units", "u") == ["hokum", "haiku"] and hosts_of(m, "units", "v") == ["wcgpu0"]


# ---- overrides


def test_override_beats_the_entity_and_add_extends(load):
    m = load("""
[package.a]
version = "1"
extras = ["x"]
[[assign]]
on = "*"
packages = ["a"]
[[override]]
on = "seat"
packages = ["a"]
version = "2"
extras.add = ["y"]
[[override]]
on = "haiku"
packages = ["a"]
extras.add = ["x", "z"]
[[override]]
on = "gpu"
packages = ["a"]
extras = ["w"]
""")
    got = {str(p.at["on"]): (p["version"], p["extras"], p["n"]) for p in m.items("packages")}
    assert got == {"hokum": ("2", ["x", "y"], 1), "haiku": ("2", ["x", "y", "z"], 1),
                   "yobox": ("1", ["x"], 1), "wcgpu0": ("1", ["w"], 1)}  # fmt: skip
    assert m.entity("packages", "a")["extras"] == ["x"]
    assert "override #1 + c.toml: override #2" in m.why("packages", "a", on="haiku")


def test_overrides_that_disagree_are_an_error_only_where_both_apply(load):
    text = """
[units.u]
on = "%s"
[[override]]
on = "seat"
units = ["u"]
keep = "always"
[[override]]
on = "home"
units = ["u"]
keep = "session"
"""
    with pytest.raises(TeliError, match="u at on=hokum: keep is 'always' by .*#1 but 'session' by .*#2"):
        load(text % "*")
    assert load(text % "yobox").warnings == ["c.toml: override #1: applies to nothing"]


# ---- roles and templates


def test_pairs(load):
    m = load("""
[tunnels.t]
from = "home"
to = "seat, gpu"
port = 1
[[exclude]]
to = "gpu"
from = "haiku"
tunnels = ["t"]
""")
    assert [str(p.at["to"]) for p in m.items("tunnels", **{"from": "haiku"})] == ["hokum"]  # not itself
    assert [str(p.at["to"]) for p in m.items("tunnels", **{"from": "yobox"})] == ["hokum", "haiku", "wcgpu0"]


def test_templates_see_fields_and_roles(load):
    text = """
[clones.dev]
host = "*"
repo = ["a", "b"]
root = "dev"
path = "{host.destination}:{root}/{repo}/{{name}}/{name}"
[[override]]
host = "gpu"
repo = "b"
clones = ["dev"]
root = "src"
"""
    paths = [p["path"] for p in load(text).items("clones", host="wcgpu0")]
    assert paths == ["bviren@wcgpu0:dev/a/{name}/dev", "bviren@wcgpu0:src/b/{name}/dev"]
    for bad, why in (("{nope}", "no {nope} here"), ("{host.nope}", "no {host.nope}"), ("{repo.x}", "no {repo.x}"),
                     ("{host.id}", "host.id is not set"), ("{", "stray"), ("{path}", "no {path}")):  # fmt: skip
        with pytest.raises(TeliError, match="clones.dev"):
            load(text.replace("{host.destination}", bad))
        with pytest.raises(TeliError) as e:
            load(text.replace("{host.destination}", bad))
        assert why in str(e.value)


# ---- mistakes


def test_a_shared_file_only_warns_of_what_it_does_not_know(load):
    new = FLEET + 'color = "red"\n[future]\nx = 1\n'
    m = load(hosts=new.replace("[hosts.hokum]", "work.shape = 1\n[hosts.hokum]"))
    assert len(m.warnings) == 3 and any("color" in w for w in m.warnings)
    with pytest.raises(TeliError, match="account must be a non-empty string"):  # known, but wrong
        load(hosts=FLEET + "account = 3\n")


@pytest.mark.parametrize("text, message", [
    ("[future]\nx = 1", "unknown keys future"),
    ('[package.a]\ncolor = "red"', r"\[package.a\]: unknown keys color"),
    ("[package.a]\nn = true", "must be an integer"),
    ('[units.u]\non = "*"\nkeep = "x"', "must be one of always, session"),
    ("[units.u]", "needs on"),
    ('[units.u]\non = "hoem"', "hoem: not a name or tag in hosts"),
    ('[units.u]\non = "a++b"', "bad selector"),
    ('[tunnels.t]\nfrom = "*"', "needs to"),
    ('[package.a]\nsource = "x"', "no 'x' in sources"),
    ('[sets]\ns = ["x:a"]', "no 'x' in sources"),
    ('[sets]\ns = ["a"]', "a: no such name or tag in packages"),
    ('[sets]\na = ["pypi:a"]', "a is also a tag of packages, in c.toml: .sets. a; rename the tag"),
    ('[sets]\na = ["b"]\nb = ["a"]', "implies itself: a > b > a"),
    ('[sources.m]\n[sets]\na = ["pypi:x"]\nb = ["m:x"]', "m:x, but source is 'pypi'"),
    ('[package."a b"]', "not a good name"),
    ('[hosts.haiku]', "also declared by h.toml"),
    ('[assign]\non = "*"', r"write \[\[assign\]\]"),
    ('[[assign]]\non = "*"\nunits = ["u"]', "needs packages"),
    ('[package.a]\n[[assign]]\npackages = ["a"]', "assign #1: needs on"),
    ('[package.a]\n[[exclude]]\npackages = ["a"]', "exclude #1: needs on"),
    ('[package.a]\n[[assign]]\non = "*"\npackages = ["a"]\nversion = "1"', "unknown keys version"),
    ('[package.a]\n[[override]]\non = "*"\npackages = ["a"]', "sets nothing"),
    ('[package.a]\n[[override]]\non = "*"\npackages = ["a"]\nversion.add = "1"', "version must be a non-empty string"),
    ('[package.a]\n[[override]]\non = "*"\npackages = ["a"]\nsource = "x"', "override #1: source: no 'x' in sources"),
    ('[package.a]\nn = 1\nunset = ["n"]', "n: both given and unset"),
    ('[package.a]\nunset = ["color"]', "unset: unknown keys color"),
    ('[package.a]\nunset = "n"', "expected a list of strings"),
    ('[package.a]\nextras = 1', "extras must be a list of strings"),
    ('[package.a]\n[[override]]\non = "*"\npackages = ["a"]\nextras.add = ["x"]\nunset = ["extras"]',
     "extras: both added to and unset"),
    ('[units.u]\nunset = ["on"]', "needs on"),
    ("x = ", "c.toml: Invalid value"),
])  # fmt: skip
def test_mistakes(load, text, message):
    with pytest.raises(TeliError, match=message) as e:
        load(text)
    assert "c.toml" in str(e.value)


def test_settings_pass_through_and_missing_files_are_errors(load, tmp_path):
    assert load("nag_days = 3").settings == {"nag_days": 3}
    with pytest.raises(TeliError, match="No such file"):
        SCHEMA.load(tmp_path / "none.toml")


def test_schema_mistakes():
    for kinds in (
        [Kind("a", roles={"on": "b"})],
        [Kind("a", table="t"), Kind("b", table="t")],
        [Kind("a", fields={"units": str}), Kind("units", roles={"r": list})],  # ambiguous in a rule
        [Kind("a", fields={"tags": list})],
        [Kind("a", assignable=True)],
    ):
        with pytest.raises(ValueError):
            Schema(*kinds)
