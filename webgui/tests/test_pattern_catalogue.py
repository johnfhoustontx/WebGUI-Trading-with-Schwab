"""Chart patterns on Settings -> Configuration: each from its own file, by itself."""
import pathlib
import subprocess

import pytest

import config_schema as cs
import config_store as store
import pattern_catalogue

ROOT = pathlib.Path(__file__).resolve().parents[2]
GOOD = """[zz]
over = 5
[about]
title = "A new one"
summary = "What it is."
[about.over]
label = "Over"
kind = "int"
unit = "days"
min = 1
max = 9
"""


def files(folder):
    return pattern_catalogue.files(folder, cs.ConfigFile, cs.Section, cs.Field)


def test_a_new_file_appears_with_its_own_words(tmp_path):
    (tmp_path / "zz.toml").write_text(GOOD)
    (cfg,) = files(tmp_path)
    assert (cfg.name, cfg.title, cfg.summary) == ("patterns/zz.toml", "A new one", "What it is.")
    (field,) = cfg.sections[0].fields
    assert field == cs.Field("zz.over", "Over", kind="int", unit="days", min=1, max=9)


@pytest.mark.parametrize("bad", [
    "not toml", GOOD.replace("over = 5", "over = 5\nmore = 1"), GOOD.replace("[zz]", "[other]"),
    GOOD.replace('label = "Over"', 'label = ""'), GOOD.replace('unit = "days"', 'colour = "x"'),
    GOOD.replace("min = 1", 'min = "one"'),
    GOOD.replace('"A new one"', "3"), GOOD.replace('"What it is."', "3"),
    GOOD.replace('"days"', "3"), GOOD.replace('"days"', '"days"\nhelp = 3'),
    GOOD.replace('"int"', '"integer"'), GOOD.replace('"int"', '"choice"'),
    GOOD.replace('"int"', '"bool"'), GOOD.replace("over = 5", 'over = "abc"'),
    GOOD.replace("over = 5", "over = 5.5"), GOOD.replace("over = 5", "over = true"),
    "zz = 5\n" + GOOD.split("over = 5\n")[1], GOOD.split("[about]")[0]])
def test_a_file_with_a_mistake_is_left_out_and_the_others_still_show(tmp_path, bad, caplog):
    (tmp_path / "aa.toml").write_text(GOOD.replace("zz", "aa"))
    assert len(files(tmp_path)) == 1                    # only the mistake keeps it out
    (tmp_path / "aa.toml").write_text(bad.replace("zz", "aa"))
    (tmp_path / "zz.toml").write_text(GOOD)
    assert [c.name for c in files(tmp_path)] == ["patterns/zz.toml"]
    assert "config/patterns/aa.toml is left out" in caplog.text


def test_every_shipped_pattern_is_there_and_may_be_changed():
    shipped = {f"patterns/{p.name}" for p in (ROOT / "config" / "patterns").glob("*.toml")}
    assert {c.name for c in cs.PATTERNS} == shipped and len(shipped) >= 3
    assert set(cs.PATTERNS) <= set(cs.EDITABLE)


def test_a_saved_change_goes_beside_the_patterns_and_never_into_the_tracked_file(
        tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_CONFIG_OVERRIDES_IN_TESTS", "1")
    (tmp_path / "patterns").mkdir()
    tracked = tmp_path / "patterns" / "zz.toml"
    tracked.write_text(GOOD)
    monkeypatch.setattr(store, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(store, "CHANGE_LOG", tmp_path / "local" / "changes.jsonl")
    store.save("patterns/zz.toml", {"zz": {"over": 7}}, changes=[("zz › over", 5, 7)])
    assert tracked.read_text() == GOOD
    assert (tmp_path / "patterns" / "local" / "zz.toml").exists()
    shipped, over = store.load("patterns/zz.toml")
    assert shipped == {"zz": {"over": 5}} and over == {"zz": {"over": 7}}
    assert store.override_label("patterns/zz.toml") == "config/patterns/local/zz.toml"
    assert store.override_label("paper.toml") == "config/local/paper.toml"


def test_git_ignores_a_saved_change():
    """A change git could see would dirty the prod checkout, and promote refuses that."""
    done = subprocess.run(["git", "check-ignore", "-q", "config/patterns/local/double.toml"],
                          cwd=ROOT)
    assert done.returncode == 0
