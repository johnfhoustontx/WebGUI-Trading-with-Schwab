"""The warm standby's configuration and the machine-local box identity.

Design: docs/plans/2026-11-22-warm-standby-design.md
"""
import ast
import os
import pathlib
import sys

import pytest

from shared import standby_config as sc
from shared.standby_config import Identity


@pytest.fixture(autouse=True)
def _fresh():
    sc.reset_cache()
    yield
    sc.reset_cache()


def test_defaults_when_file_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, "load", sc.toml_loader(tmp_path / "missing.toml", sc.DEFAULTS,
                                                   label="standby.toml")[0])
    s = sc.sync_settings()
    assert s["keep"] == 3
    assert s["at"] == "22:15"
    assert s["max_age_h"] == 80
    assert s["max_shrink_pct"] == 50
    assert isinstance(s["generations"], pathlib.Path)
    assert "~" not in str(s["generations"])
    assert "options-scanner/gex_history.db" in s["shrink_stores"]


def test_shipped_file_holds_two_boxes_and_two_neighbours():
    assert set(sc.boxes()) == {"vps2", "vps3"}
    assert sc.boxes()["vps3"]["ssh"] == ["trading-standby", "192.227.249.22"]
    names = [n["name"] for n in sc.neighbours()]
    assert names == ["cos-hub", "neuralstrike-reports"]
    assert sc.neighbours()[1]["files"] == [".config/neuralstrike/claude.env"]


def _from(monkeypatch, tmp_path, text):
    f = tmp_path / "standby.toml"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setattr(sc, "load", sc.toml_loader(f, sc.DEFAULTS, label="standby.toml")[0])


def test_fence_and_watch_defaults(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, "load", sc.toml_loader(tmp_path / "missing.toml", sc.DEFAULTS,
                                                   label="standby.toml")[0])
    assert sc.fence_settings() == {"lookup_timeout_s": 4, "lookup_retry_s": 12,
                                   "lookup_pause_s": 2, "peer_probe_timeout_s": 5}
    assert sc.watch_settings() == {"status_max_age_h": 26}


def test_shipped_file_matches_the_fence_and_watch_defaults():
    assert sc.fence_settings() == sc.DEFAULTS["fence"]
    assert sc.watch_settings() == sc.DEFAULTS["watch"]


def test_fence_value_past_its_bound_is_its_default(monkeypatch, tmp_path):
    _from(monkeypatch, tmp_path,
          "[fence]\nlookup_retry_s = 60\npeer_probe_timeout_s = 7\nlookup_timeout_s = true\n"
          "[watch]\nstatus_max_age_h = 0\n")
    got = sc.fence_settings()
    assert got["lookup_retry_s"] == 12 and got["peer_probe_timeout_s"] == 7
    assert got["lookup_timeout_s"] == 4
    assert sc.watch_settings()["status_max_age_h"] == 26


def test_identity_round_trip(tmp_path):
    p = tmp_path / "sub" / "box.toml"
    sc.write_identity(Identity("vps3", "standby", False), p)
    assert sc.read_identity(p) == Identity("vps3", "standby", False)
    sc.write_identity(Identity("vps3", "prod", True), p)
    assert sc.read_identity(p) == Identity("vps3", "prod", True)
    assert not [f for f in p.parent.iterdir() if f != p]
    if os.name == "posix":
        assert (p.stat().st_mode & 0o777) == 0o600


def test_identity_absent_is_none(tmp_path):
    assert sc.read_identity(tmp_path / "nope.toml") is None


def test_identity_bad_role_is_none(tmp_path):
    p = tmp_path / "box.toml"
    p.write_text('self = "vps2"\nrole = "boss"\ntaking_over = false\n')
    assert sc.read_identity(p) is None


def test_identity_unreadable_is_none(tmp_path):
    p = tmp_path / "box.toml"
    p.write_text("this is = = not toml")
    assert sc.read_identity(p) is None


def test_peer_is_the_other_box():
    name, entry = sc.peer(Identity("vps2", "prod", False))
    assert name == "vps3"
    assert entry["public_ip"] == "192.227.249.22"
    assert sc.peer(Identity("vps3", "standby", False))[0] == "vps2"


def test_peer_rejects_unknown_self():
    with pytest.raises(ValueError):
        sc.peer(Identity("vps9", "prod", False))


def test_peer_rejects_a_config_without_two_boxes(monkeypatch):
    monkeypatch.setattr(sc, "boxes", lambda: {"vps2": {}, "vps3": {}, "vps4": {}})
    with pytest.raises(ValueError):
        sc.peer(Identity("vps2", "prod", False))


def test_import_set_is_stdlib_config_toml_repo_paths():
    tree = ast.parse(pathlib.Path(sc.__file__).read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            mods.add(node.module)
    stdlib = set(sys.stdlib_module_names)
    extra = {m for m in mods
             if m.split(".")[0] not in stdlib
             and m not in {"repo_paths", "shared.config_toml"}}
    assert not extra, extra


# --- a box's own mail site (Mailcow on the standby) ---------------------------

def test_only_the_box_that_runs_mail_has_a_mail_site():
    assert sc.mail_site("vps3") == {
        "hosts": ["mail.neuralstrike.co", "autodiscover.neuralstrike.co",
                  "autoconfig.neuralstrike.co"], "http_port": 8080}
    assert sc.mail_site("vps3") == {
        "hosts": sc.DEFAULTS["boxes"]["vps3"]["mail_hosts"],
        "http_port": sc.DEFAULTS["boxes"]["vps3"]["mail_http_port"]}
    assert sc.mail_site("vps2") is None
    assert sc.mail_site("nobody") is None


def test_a_mail_site_is_read_from_the_file(monkeypatch, tmp_path):
    _from(monkeypatch, tmp_path, """
[boxes.vps2]
mail_hosts = ["mail.example.org", "autodiscover.example.org"]
mail_http_port = 8090
""")
    assert sc.mail_site("vps2") == {
        "hosts": ["mail.example.org", "autodiscover.example.org"], "http_port": 8090}


@pytest.mark.parametrize("hosts", [
    [], "mail.example.org", ["mail.example.org", 7], ["mail example.org"],
    ["mail.example.org {"], ["http://mail.example.org"], ["MAIL.example.org"],
    ["mail.example.org:8443"], ["localhost"], ["-mail.example.org"],
])
def test_an_unusable_mail_host_means_no_mail_site(monkeypatch, tmp_path, hosts):
    """A host is written into the Caddyfile as a bare token, so one that is not
    a plain lower-case DNS name gives no site at all, never a broken file."""
    import json
    _from(monkeypatch, tmp_path, "\n".join(
        ["[boxes.vps2]", f"mail_hosts = {json.dumps(hosts)}", ""]))
    assert sc.mail_site("vps2") is None


@pytest.mark.parametrize("port", [0, 80, 443, 1023, 65536, 8081, 9081, 65510, True, "8080", 8.5])
def test_an_unusable_mail_port_reads_as_the_shipped_one(monkeypatch, tmp_path, port):
    """8081, 9081 and 65510 are the ports Mailcow's own documentation forbids."""
    import json
    _from(monkeypatch, tmp_path, "\n".join(
        ["[boxes.vps2]", 'mail_hosts = ["mail.example.org"]',
         f"mail_http_port = {json.dumps(port)}", ""]))
    assert sc.mail_site("vps2")["http_port"] == sc.MAIL_HTTP_PORT


def test_the_mail_port_is_none_of_this_stacks_own():
    import repo_paths
    ours = {v for k, v in vars(repo_paths).items()
            if k.endswith("_PORT") and isinstance(v, int)}
    assert sc.MAIL_HTTP_PORT not in ours
