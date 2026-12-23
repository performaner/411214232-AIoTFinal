import random
import wave
from pathlib import Path

import pytest
from speech import Transcriber, count_words

pytest.importorskip("sherpa_onnx")
EXPECTED = "對我做了介紹那麼我想說的是呢大家如果對我的研究感興趣呢"


@pytest.fixture(scope="module")
def transcriber():
    result = Transcriber()
    assert result.error is None
    return result


def chunks():
    with wave.open(str(Path(__file__).parent / "data" / "speech.wav")) as f:
        data = f.readframes(-1)
    return list(enumerate(data[i : i + 6400] for i in range(0, len(data), 6400)))


def test_counts_chinese_and_english():
    assert count_words("今天介紹 Arduino UNO Q，共 3 點") == 10


def test_recognizes_traditional_chinese(transcriber):
    transcriber.begin()
    for seq, pcm in chunks():
        transcriber.feed(seq, pcm)
    transcriber.finish()
    assert transcriber.text == EXPECTED
    assert transcriber.words == len(EXPECTED)


def test_slightly_shuffled_chunks_are_put_back_in_order(transcriber):
    parts = chunks()
    rng = random.Random(3)
    parts.sort(key=lambda part: part[0] + rng.uniform(0, 1.9))
    transcriber.begin()
    for seq, pcm in parts:
        transcriber.feed(seq + 40, pcm)
    transcriber.finish()
    assert transcriber.text == EXPECTED


def test_cancel_then_restart_starts_clean(transcriber):
    transcriber.begin()
    for seq, pcm in chunks():
        transcriber.feed(seq, pcm)
    transcriber.cancel()
    transcriber.begin()
    transcriber.finish()
    assert transcriber.words == 0


class FakeRefiner:
    ready = True

    def __init__(self):
        self.seconds = []

    def recognize(self, samples, rate):
        self.seconds.append(len(samples) / rate)
        return "这是 Arduino 专题。"


def test_finished_sentences_are_replaced_by_the_second_model():
    refiner = FakeRefiner()
    transcriber = Transcriber(refiner)
    transcriber.begin()
    for seq, pcm in chunks():
        transcriber.feed(seq, pcm)
    transcriber.finish()
    assert len(refiner.seconds) == 1 and refiner.seconds[0] == pytest.approx(6.1, abs=0.3)
    assert transcriber.text == "這是 Arduino 專題。"
    assert transcriber.words == 5


def test_live_word_count_uses_the_corrected_sentence():
    transcriber = Transcriber()
    transcriber._history = [(0.0, 0), (1.0, 2), (2.0, 4), (3.0, 4), (4.0, 7)]
    transcriber._spans = [(0, 2)]
    transcriber._done_words = 4
    transcriber._seconds = 4.0
    transcriber._correct_history(0, 6)
    assert [words for _, words in transcriber._history] == [0, 3, 6, 6, 9]
    assert transcriber._done_words == 6
    assert transcriber.recent_words(3) == 6
