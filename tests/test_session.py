import random

import numpy as np
from display import HEIGHT, ICONS, WIDTH, Display, number, render
from helpers import RATE, noise, pcm, speech
from session import CALIBRATING, FINISHED, IDLE, RUNNING, SCORING, Session


class FakeTranscriber:
    """假裝每分鐘固定辨識出 per_minute 個字。"""

    error = None
    lag = 0.0
    pending = 0

    def __init__(self, per_minute=190):
        self.per_minute = per_minute
        self.cancel()

    def begin(self):
        self.chunks = 0

    cancel = begin

    def feed(self, seq, pcm):
        self.chunks += 1

    def finish(self):
        pass

    @property
    def words(self):
        return round(self.chunks * 0.2 * self.per_minute / 60)

    @property
    def text(self):
        return "字" * self.words

    def recent_words(self, seconds):
        return round(seconds * self.per_minute / 60) if self.chunks * 0.2 >= seconds - 2 else None


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def play(session, clock, samples, pose, seq):
    """以 0.2 秒為單位送入聲音與臉部角度，回傳 (下一個編號, 出現過的提醒)。"""
    size = RATE // 5
    seen = []
    for i in range(0, len(samples), size):
        session.add_audio(seq, pcm(samples[i : i + size]))
        session.add_pose(pose)
        seq += 1
        clock.now += 0.2
        seen.append(session.tick()["advice"])
    return seq, seen


def begin(target=60, base=(5.0, -8.0)):
    clock = Clock()
    session = Session(FakeTranscriber(), clock)
    session.start(target)
    assert session.tick()["state"] == CALIBRATING
    seq, _ = play(session, clock, noise(3.2), base, 0)
    assert session.tick()["state"] == RUNNING
    return session, clock, seq


def sentences(seconds):
    return np.concatenate([np.concatenate([speech(5.4, 190), noise(0.6)]) for _ in range(int(seconds / 6))])


def test_good_presentation():
    session, clock, seq = begin()
    _, seen = play(session, clock, sentences(60), (8.0, -5.0), seq)
    session.finish()
    report = session.report
    assert session.state == FINISHED
    assert set(seen) == {"ok"}
    assert report["total"] >= 95, report
    assert report["audio_complete"]
    assert len(report["timeline"]) in (59, 60)


def test_live_advice():
    session, clock, seq = begin()
    seq, seen = play(session, clock, sentences(12), (60.0, 0.0), seq)
    assert seen[-1] == "gaze"
    seq, seen = play(session, clock, noise(5), (5.0, -8.0), seq)
    assert seen[-1] == "silence"
    seq, seen = play(session, clock, sentences(6), None, seq)
    assert seen[-1] == "no_face"
    session._transcriber.per_minute = 320
    seq, seen = play(session, clock, speech(12, 280), (5.0, -8.0), seq)
    assert seen[-1] == "fast"
    for _ in range(12):
        clock.now += 0.25
        advice = session.tick()["advice"]
    assert advice == "no_audio"


def test_out_of_order_audio_gives_same_result():
    reports = []
    for shuffled in (False, True):
        session, clock, seq = begin()
        samples = sentences(30)
        chunks = [(seq + i, pcm(c)) for i, c in enumerate(np.array_split(samples, 150))]
        if shuffled:
            random.Random(1).shuffle(chunks)
        for number_, chunk in chunks:
            session.add_audio(number_, chunk)
        clock.now += 30
        session.finish()
        reports.append(session.report)
    assert reports[0] == reports[1]


def test_cancel_and_restart():
    session, clock, _ = begin()
    session.cancel()
    assert session.tick()["state"] == IDLE
    session.start(60)
    assert session.report is None


def test_every_screen_fits_the_matrix():
    for icon in ICONS.values():
        assert len(icon) == HEIGHT - 2 and all(len(row) == WIDTH for row in icon)
    for value in (0, 7, 85, 100):
        assert [len(row) for row in number(value)] == [WIDTH] * HEIGHT
    base = {"elapsed": 50, "target": 60, "advice": "ok"}
    for state in (IDLE, CALIBRATING, RUNNING, SCORING, FINISHED):
        frame, _, _ = render({**base, "state": state}, {"total": 88})
        assert len(frame) == WIDTH * HEIGHT and max(frame) <= 7


def test_display_only_sends_changes_and_survives_errors():
    class Bridge:
        calls, broken = [], False

        def call(self, name, *args, timeout=None):
            if self.broken:
                raise TimeoutError
            self.calls.append(name)

    bridge = Bridge()
    display = Display(bridge)
    first = render({"state": IDLE}, None)
    assert display._send(first) and display._send(first)
    assert bridge.calls == ["draw", "set_time_led", "set_status_led"]
    bridge.broken = True
    assert not display._send(render({"state": RUNNING, "elapsed": 1, "target": 60, "advice": "gaze"}, None))
    assert not display.connected


def test_hidden_face_gets_no_gaze_points():
    session, clock, seq = begin()
    play(session, clock, sentences(12), None, seq)
    session.finish()
    assert session.report["items"][0]["score"] == 0


def test_gaze_is_left_out_when_the_face_model_is_unavailable():
    session, clock, _ = begin()
    session._gaze.clear()  # 校正結束後已經收到的畫面
    session.add_pose(None, usable=False)
    clock.now += 12
    session.finish()
    assert session.report["items"][0]["score"] is None


def test_volume_uses_the_same_scale_as_scoring():
    session, clock, seq = begin()
    seq, _ = play(session, clock, speech(3, 190), (5.0, -8.0), seq)
    assert session.tick()["volume_zone"] == "good"
    play(session, clock, noise(3), (5.0, -8.0), seq)
    assert session.tick()["volume_zone"] == "quiet"


def seconds_until(seen, advice):
    return seen.index(advice) * 0.2


def test_advice_follows_a_change_of_pace():
    session, clock, seq = begin(300)
    words = []  # 每個片段辨識出的字數
    transcriber = session._transcriber
    transcriber.feed = lambda seq, pcm: words.append(transcriber.per_minute / 300)
    transcriber.recent_words = lambda seconds: sum(words[-round(seconds / 0.2):])
    pose = (5.0, -8.0)
    transcriber.per_minute = 320
    seq, seen = play(session, clock, speech(40, 280), pose, seq)
    assert seen[-1] == "fast"
    transcriber.per_minute = 100
    seq, seen = play(session, clock, speech(40, 280), pose, seq)
    assert seconds_until(seen, "ok") <= 6 and seen[-1] == "slow"
    transcriber.per_minute = 320
    _, seen = play(session, clock, speech(40, 280), pose, seq)
    assert seconds_until(seen, "ok") <= 6 and seen[-1] == "fast"


def test_advice_follows_a_change_of_volume():
    session, clock, seq = begin(300)
    pose = (5.0, -8.0)
    seq, _ = play(session, clock, speech(20, 190), pose, seq)
    seq, seen = play(session, clock, speech(15, 190, level=0.006), pose, seq)
    assert seconds_until(seen, "quiet") <= 3 and seen[-1] == "quiet"
    _, seen = play(session, clock, speech(15, 190), pose, seq)
    assert seconds_until(seen, "ok") <= 3 and seen[-1] == "ok"


def test_advice_does_not_flicker():
    session, _, _ = begin()
    steps = [{"fast"}, set(), {"fast"}, {"fast"}, {"fast"}, set(), {"fast"}, set(), set()]
    shown = [session._settle(current, i * 0.2) for i, current in enumerate(steps)]
    assert shown == [[], [], [], ["fast"], ["fast"], ["fast"], ["fast"], ["fast"], []]


def test_every_problem_is_shown_at_the_same_time():
    session, clock, seq = begin(300)
    session._transcriber.per_minute = 320
    seq, _ = play(session, clock, speech(10, 280), (5.0, -8.0), seq)
    seq, _ = play(session, clock, speech(6, 280, level=0.006), (60.0, 0.0), seq)
    status = session.tick()
    assert set(status["messages"]) == {"講慢一點", "聲音再大一點", "抬頭看觀眾"}
    assert status["advice"] in ("quiet", "gaze")  # LED 顯示最新的提醒


def test_gaze_and_silence_are_noticed_quickly():
    session, clock, seq = begin(300)
    seq, _ = play(session, clock, sentences(12), (5.0, -8.0), seq)
    seq, seen = play(session, clock, speech(6, 190), (60.0, 0.0), seq)
    assert seconds_until(seen, "gaze") <= 2
    _, seen = play(session, clock, noise(6), (5.0, -8.0), seq)
    assert seconds_until(seen, "silence") <= 2.6


def test_live_rate_is_accurate_with_uneven_speech():
    session, clock, seq = begin(300)
    words = []
    transcriber = session._transcriber
    transcriber.recent_words = lambda seconds: sum(words[-round(seconds / 0.2):])
    rng = random.Random(2)
    rates = []
    for _ in range(20):  # 每句快慢不同，平均每分鐘 200 字，句子之間停頓 0.6 秒
        per_minute = rng.choice([170, 200, 230])
        transcriber.feed = lambda seq, pcm: words.append(per_minute / 300)
        seq, _ = play(session, clock, speech(3.4, 280), (5.0, -8.0), seq)
        transcriber.feed = lambda seq, pcm: words.append(0)
        seq, _ = play(session, clock, noise(0.6), (5.0, -8.0), seq)
        rates.append(session.tick()["rate"])
    assert rates[0] is None  # 資料太少時不顯示
    expected = 200 * 3.4 / 4
    assert all(abs(rate / expected - 1) < 0.1 for rate in rates[8:])
