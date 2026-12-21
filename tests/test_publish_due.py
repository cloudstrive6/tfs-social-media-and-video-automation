"""Cloud timer for one-off posts: only a due, approved request is picked; it moves to done/ so it is tried once."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location("publish_due", Path(__file__).parents[1] / "scripts" / "publish_due.py")
pd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pd)

NOW = datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc)


def req(root, name, at, **extra):
    folder = root / pd.SCHEDULED
    folder.mkdir(parents=True, exist_ok=True)
    d = {"key": f"publish/{name}", "at": at.isoformat(), "approved_by": "owner"} | extra
    (folder / f"{name}.json").write_text(json.dumps(d), encoding="utf-8")


def test_not_yet_due_waits(tmp_path):
    req(tmp_path, "a", NOW + timedelta(minutes=30))
    path, notes = pd.pick(tmp_path, NOW)
    assert path is None and notes[0].startswith("WAIT")


def test_due_is_picked(tmp_path):
    req(tmp_path, "a", NOW - timedelta(minutes=4))
    path, _ = pd.pick(tmp_path, NOW)
    assert path.name == "a.json"


def test_stale_is_never_posted(tmp_path):
    req(tmp_path, "a", NOW - timedelta(hours=7))
    path, notes = pd.pick(tmp_path, NOW)
    assert path is None and notes[0].startswith("STALE")


def test_earliest_due_first(tmp_path):
    req(tmp_path, "late", NOW - timedelta(minutes=1))
    req(tmp_path, "early", NOW - timedelta(minutes=20))
    path, _ = pd.pick(tmp_path, NOW)
    assert path.name == "early.json"


def test_bad_files_skipped(tmp_path):
    req(tmp_path, "noapproval", NOW, approved_by="")
    req(tmp_path, "naive", NOW)
    f = tmp_path / pd.SCHEDULED / "naive.json"
    f.write_text(json.dumps({"key": "publish/naive", "at": "2026-12-21T16:00:00", "approved_by": "owner"}))
    req(tmp_path, "badkey", NOW, key="publish/../x")
    path, notes = pd.pick(tmp_path, NOW)
    assert path is None and len(notes) == 3 and all(n.startswith("SKIP") for n in notes)


def test_main_moves_to_done_and_prints_key(tmp_path, capsys, monkeypatch):
    req(tmp_path, "a", datetime.now(timezone.utc) - timedelta(minutes=1))
    assert pd.main(["x", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "publish/a"
    assert not (tmp_path / pd.SCHEDULED / "a.json").exists()
    assert (tmp_path / pd.DONE / "a.json").exists()
    assert pd.main(["x", str(tmp_path)]) == 0                      # second run: nothing due, nothing printed
    assert capsys.readouterr().out.strip() == ""


def test_no_folder_is_fine(tmp_path):
    assert pd.pick(tmp_path, NOW) == (None, [])


def test_key_must_be_one_word(tmp_path):
    req(tmp_path, "a", NOW, key="publish/a --key publish/b")
    req(tmp_path, "b", NOW, key="publish/b\nx")
    path, notes = pd.pick(tmp_path, NOW)
    assert path is None and len(notes) == 2


def test_key_already_sent_is_skipped(tmp_path):
    req(tmp_path, "a", NOW)
    (tmp_path / pd.DONE).mkdir(parents=True)
    (tmp_path / pd.DONE / "old.json").write_text(json.dumps(
        {"key": "publish/a", "at": NOW.isoformat(), "approved_by": "owner"}), encoding="utf-8")
    path, notes = pd.pick(tmp_path, NOW)
    assert path is None and "already sent" in notes[0]


def test_key_sent_by_direct_request_is_skipped(tmp_path):
    req(tmp_path, "a", NOW)
    (tmp_path / "publish-requests" / "a.json").write_text(json.dumps({"key": "publish/a"}), encoding="utf-8")
    path, notes = pd.pick(tmp_path, NOW)
    assert path is None and "already sent" in notes[0]


def test_never_early(tmp_path):
    req(tmp_path, "a", NOW + timedelta(minutes=1))
    assert pd.pick(tmp_path, NOW)[0] is None
