import pytest
from scoring import WEIGHTS, score_session

GOOD = {
    "speech_seconds": 200, "loudness": 25, "variation": 2,
    "long_pauses": 0, "longest_pause": 1, "longest_stretch": 10, "trailing_silence": 0,
}


def items(report):
    return {i["key"]: i["score"] for i in report["items"]}


def test_weights_add_up_to_100():
    assert sum(WEIGHTS.values()) == 100


def test_perfect_score():
    assert score_session(GOOD, 190, {}, 0.95, 300, 300)["total"] == 100


@pytest.mark.parametrize("duration, points", [(315, 15), (285, 15), (360, 0), (240, 0), (337.5, 8)])
def test_time_score(duration, points):
    assert items(score_session(GOOD, 190, {}, 1, duration, 300))["time"] == points


def test_short_target_is_stricter():
    assert items(score_session(GOOD, 190, {}, 1, 36, 60))["time"] == 0


def test_no_speech_gets_no_voice_points():
    scores = items(score_session({**GOOD, "speech_seconds": 1}, 190, {}, 1, 300, 300))
    assert scores["rate"] == scores["volume"] == scores["pause"] == 0


def test_missing_camera_is_left_out():
    report = score_session(GOOD, 190, {}, None, 300, 300)
    assert items(report)["gaze"] is None
    assert report["total"] == 100


def test_worst_item_is_first_tip():
    assert "觀眾" in score_session(GOOD, 190, {}, 0.1, 300, 300)["tips"][0]


@pytest.mark.parametrize("rate, points", [(160, 15), (220, 15), (320, 0), (90, 0), (270, 8)])
def test_rate_score(rate, points):
    assert items(score_session(GOOD, rate, {}, 1, 300, 300))["rate"] == points


def test_missing_recognition_is_left_out():
    report = score_session(GOOD, None, None, 1, 300, 300)
    assert items(report)["rate"] is None
    assert report["total"] == 100


@pytest.mark.parametrize("ratio, points", [(0.95, 25), (0.8, 16), (0.6, 8), (0.4, 0)])
def test_gaze_score(ratio, points):
    assert items(score_session(GOOD, 190, {}, ratio, 300, 300))["gaze"] == points


@pytest.mark.parametrize(
    "level, low, high, audio, rate, fillers, gaze, duration",
    [
        ("優秀", 95, 100, (28, 2.5, 0, 12), 190, {"然後": 3}, 0.96, 182),
        ("不錯", 85, 93, (24, 3.5, 1, 16), 215, {"然後": 9}, 0.88, 188),
        ("普通", 60, 75, (20, 4.5, 3, 19), 240, {"然後": 16}, 0.75, 200),
        ("偏弱", 30, 50, (17, 6, 5, 24), 260, {"然後": 24}, 0.6, 225),
        ("很差", 0, 20, (12, 8, 8, 32), 290, {"然後": 32}, 0.4, 270),
    ],
)
def test_scores_separate_good_and_poor_talks(level, low, high, audio, rate, fillers, gaze, duration):
    """三分鐘報告的五種程度，避免普通表現就拿到高分。"""
    loudness, variation, long_pauses, stretch = audio
    talk = {
        "speech_seconds": 150, "loudness": loudness, "variation": variation,
        "long_pauses": long_pauses, "longest_stretch": stretch,
    }
    assert low <= score_session(talk, rate, fillers, gaze, duration, 180)["total"] <= high, level


@pytest.mark.parametrize("count, points", [(10, 15), (30, 8), (50, 0)])
def test_filler_score(count, points):
    """五分鐘的報告，每分鐘 2 次以內滿分，10 次以上 0 分。"""
    assert items(score_session(GOOD, 190, {"然後": count}, 1, 300, 300))["filler"] == points


def test_filler_tip_names_the_most_used_word():
    report = score_session(GOOD, 190, {"就是": 40, "嗯": 5}, 1, 300, 300)
    assert "就是" in report["tips"][0]
