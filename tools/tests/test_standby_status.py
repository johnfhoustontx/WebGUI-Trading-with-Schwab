"""``~/standby/status.json``, the one file the nightly sync and the intraday pull
both write. Design: docs/plans/2026-12-29-intraday-copy-design.md, section 3."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools import file_lock  # noqa: E402
from tools import standby_status as st  # noqa: E402


def test_two_writers_keep_each_others_keys(tmp_path):
    st.update(tmp_path, lambda s: s.update(result="synced"))
    out = st.update(tmp_path, lambda s: s.update(intraday={"result": "accepted"}))
    assert out == st.read(tmp_path)
    assert out == {"result": "synced", "intraday": {"result": "accepted"}}


@pytest.mark.parametrize("text", ["not json", "[1, 2]"])
def test_an_unreadable_file_starts_empty(tmp_path, text):
    (tmp_path / "standby").mkdir()
    (tmp_path / "standby" / "status.json").write_text(text, encoding="utf-8")
    assert st.read(tmp_path) == {}
    assert st.update(tmp_path, lambda s: s.update(a=1)) == {"a": 1}


def test_absent_reads_empty(tmp_path):
    assert st.read(tmp_path) == {}


def test_a_held_lock_is_waited_for_then_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "WAIT_S", 0.1)
    st.update(tmp_path, lambda s: s.update(a=1))
    with file_lock.locked(tmp_path / "standby" / "status.lock") as held:
        assert held
        with pytest.raises(TimeoutError):
            st.update(tmp_path, lambda s: s.update(a=2))
    assert st.read(tmp_path) == {"a": 1}
    assert [p.name for p in (tmp_path / "standby").glob("status.json*")] == ["status.json"]
