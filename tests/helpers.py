"""合成測試聲音：每個音節是一段 200 Hz 諧波加上起伏包絡。"""

import numpy as np

RATE = 16000


def noise(seconds, level=0.001, seed=0):
    return np.random.default_rng(seed).normal(0, level, int(seconds * RATE))


def speech(seconds, per_minute, level=0.2):
    t = np.arange(int(seconds * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * 200 * k * t) / k for k in range(1, 12))
    envelope = np.sin(np.pi * t * per_minute / 60) ** 2
    return level * 0.5 * tone * (0.02 + envelope) + noise(seconds)


def pcm(samples):
    return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
