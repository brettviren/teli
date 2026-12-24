import os

import pytest

from teli import Schema, Selector, TeliError, hosts, save


@pytest.mark.parametrize("text, yes, no", [
    ("a", [("a", ""), ("x", "a")], [("x", "b")]),
    ("a+!b, c", [("x", "a"), ("x", "c b")], [("x", "a b"), ("b", "a")]),
    ("*", [("x", "")], []),
    ("!a", [("x", "")], [("a", ""), ("x", "a")]),
    ("aqua:x/y.z", [("aqua:x/y.z", "")], [("aqua", "")]),
    (["a", "b"], [("a", ""), ("b", "")], [("c", "")]),
])  # fmt: skip
def test_selector(text, yes, no):
    sel = Selector.parse(text)
    assert all(sel.matches(n, t.split()) for n, t in yes) and not any(sel.matches(n, t.split()) for n, t in no)


@pytest.mark.parametrize("text", ["", "a,", "a+", "!", "!!a", "a b", "a*", [], 3, ["a", 1]])
def test_bad_selector(text):
    with pytest.raises(TeliError):
        Selector.parse(text)


def load_hosts(text):
    return Schema(hosts.HOSTS).load("h.toml", texts={"h.toml": text})


def test_find_this_account(monkeypatch):
    m = load_hosts("""
[hosts.gpu]
account = "a"
[hosts.gpu-b]
hostname = "gpu.example.org"
account = "b"
aliases = ["b2"]
[hosts.alone]
""")
    monkeypatch.delenv("TELI_HOST", raising=False)
    monkeypatch.setattr(hosts.socket, "gethostname", lambda: "gpu.example.org")

    def login(name):
        monkeypatch.setattr(hosts.pwd, "getpwuid", lambda uid: type("P", (), {"pw_name": name}))

    for name, want in (("a", "gpu"), ("b", "gpu-b")):
        login(name)
        assert hosts.find(m).name == want
    login("c")
    with pytest.raises(TeliError, match="c on gpu is not in the hosts file"):
        hosts.find(m)
    monkeypatch.setattr(hosts.socket, "gethostname", lambda: "alone")
    assert hosts.find(m).name == "alone"  # no account fits any login
    monkeypatch.setenv("TELI_HOST", "b2")
    assert hosts.find(m)["destination"] == "b@gpu.example.org"
    with pytest.raises(TeliError, match="no host 'x'"):
        hosts.find(m, "x")


def test_one_entry_per_account():
    with pytest.raises(TeliError, match="a and b are the same account"):
        load_hosts('[hosts.a]\naccount = "x"\n[hosts.b]\nhostname = "a"\naccount = "x"\n')


def test_save_keeps_links_and_modes_and_refuses_what_is_invalid(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.write_text("old")
    real.chmod(0o640)
    link.symlink_to(real)

    def refuse(text):
        raise TeliError("no")

    with pytest.raises(TeliError):
        save(link, "new", refuse)
    assert real.read_text() == "old"
    save(link, "new", lambda t: None)
    assert link.is_symlink() and real.read_text() == "new" and real.stat().st_mode & 0o777 == 0o640
    assert sorted(os.listdir(tmp_path)) == ["link", "real"]
    save(tmp_path / "a" / "b", "x", lambda t: None)
    assert (tmp_path / "a" / "b").read_text() == "x"
