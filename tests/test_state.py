from datetime import date

from sessionguard.state import StateStore, UserUsage

from .conftest import jst


def test_roundtrip(tmp_path):
    store = StateStore(tmp_path / "sub" / "state.json")
    usages = {"yuika": UserUsage(date(2026, 12, 19), 123.45, jst(2026, 12, 19, 10, 0, 0))}
    store.save(usages)
    loaded = store.load()
    assert loaded["yuika"].date == date(2026, 12, 19)
    assert loaded["yuika"].accumulated_seconds == 123.5
    assert loaded["yuika"].last_check == jst(2026, 12, 19, 10)
    assert not (tmp_path / "sub" / "state.json.tmp").exists()


def test_missing_file(tmp_path):
    assert StateStore(tmp_path / "state.json").load() == {}


def test_broken_file(tmp_path):
    path = tmp_path / "state.json"
    for content in ["{broken", '{"users": {"a": {"date": "x"}}}', '{"users": []}', "[]"]:
        path.write_text(content, encoding="utf-8")
        assert StateStore(path).load() == {}
