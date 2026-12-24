import pytest
import schemas


@pytest.fixture(params=schemas.TOOLS)
def tool(request):
    return request.param


def test_examples_load_without_warnings(tool):
    assert schemas.load(tool).warnings == []


def test_hosts():
    m = schemas.load("clones")
    assert " ".join(h["destination"] for h in m.entities("hosts")) == (
        "bv@hokum bv@haiku bviren@heather bv@yobox bv@yozen bviren@wcgpu0 bviren@hierocles"
    )
    assert {h.name for h in m.select("hosts", "home+seat")} == {"hokum", "haiku", "heather"}


def test_per():
    m = schemas.load("per")
    here = {p.name: p for p in m.items("packages", on="yobox")}
    assert len(here) == 52
    assert here["tools"]["source"] == "mine" and here["aqua:chmln/handlr"]["version"] == "0.6.4"
    assert here["wirecell"]["source"] is None and here["wirecell"]["requirement"].startswith("git+")


def test_dee():
    m = schemas.load("dee")
    units = {p.name: p for p in m.items("units", on="yobox")}
    assert "emacs-org-mcp" not in units and units["no-gcr-ssh-agent"]["keep"] == "masked"
    assert m.entity("units", "emacs-sticky")["on_change"] == "defer"
    links = [(p.name, str(p.at["to"])) for p in m.items("tunnels", **{"from": "heather"})]
    assert links == [("bnl", "hierocles"), ("sshst", "wcgpu0"), ("sshst", "hierocles")]
    assert m.items("tunnels", to="wcgpu0")[-1]["local"] == ["{port}:localhost:22000"]  # dee's own to fill
    assert [(p.name, str(p.at["service"])) for p in m.items("instances", on="wcgpu0")] == [
        ("xero", "maggie"), ("xero", "wckb"), ("xerosere", "maggie"), ("firep", "maggie")]  # fmt: skip


def test_clones():
    m = schemas.load("clones")
    assert len(m.items("product")) == 6 * 7
    dots = m.items("product", host="wcgpu0", repo="dots")
    assert [p["path"] for p in dots] == ["bviren@wcgpu0:.config/vcsh/repo.d/dots.git"]
