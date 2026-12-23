import numpy as np
import pytest
from audio_analysis import analyze, noise_floor, pcm_levels
from helpers import noise, pcm, speech

FLOOR = noise_floor(pcm_levels(pcm(noise(3))))


def run(*parts):
    return analyze(pcm_levels(pcm(np.concatenate(parts))), FLOOR)


def test_silence_is_not_speech():
    result = run(noise(10, seed=1))
    assert result["speech_seconds"] < 0.3


def test_long_pause_counts_as_one_second():
    result = run(speech(10, 180), noise(5), speech(10, 180))
    assert result["long_pauses"] == 1
    assert result["longest_pause"] == pytest.approx(5, abs=0.4)
    assert result["rate_seconds"] == pytest.approx(21, abs=0.5)


def test_louder_voice_scores_louder():
    assert run(speech(10, 180, 0.2))["loudness"] > run(speech(10, 180, 0.02))["loudness"] + 15


def test_empty_audio():
    assert analyze(pcm_levels(b""), FLOOR)["speech_seconds"] == 0
