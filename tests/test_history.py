import history
from history import History

REPORT = {"duration": 61.4, "total": 72, "items": [{"key": "gaze", "score": 20}, {"key": "rate", "score": None}]}


def test_records_survive_restart_and_can_be_cleared(tmp_path):
    path = tmp_path / "data" / "history.json"
    History(path).add(REPORT, 1000.2)
    History(path).add({**REPORT, "total": 80}, 2000)
    records = History(path).records()
    assert [r["total"] for r in records] == [72, 80]
    assert records[0]["items"] == {"gaze": 20, "rate": None}
    History(path).clear()
    assert History(path).records() == []


def test_scores_from_other_scoring_rules_are_not_compared(tmp_path, monkeypatch):
    path = tmp_path / "history.json"
    History(path).add(REPORT, 1000)
    monkeypatch.setattr(history, "SCORING_VERSION", 999)
    assert History(path).records() == []


def test_damaged_file_is_kept_aside(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{壞掉", encoding="utf-8")
    assert History(path).records() == []
    assert path.with_suffix(".broken.json").exists()
