"""聲音分析：把麥克風的 PCM 轉成音量和停頓。"""

import numpy as np

from scoring import LONG_PAUSE_SECONDS

SAMPLE_RATE = 16000
FRAME = 160  # 10 毫秒
FRAME_SECONDS = FRAME / SAMPLE_RATE
SPEECH_MARGIN_DB = 8.0  # 比環境噪音高多少才算說話
MIN_FLOOR_DB = -65.0  # 避免完全無聲的環境把門檻拉得太低

_WINDOW = np.hanning(FRAME).astype(np.float32)
_FREQS = np.fft.rfftfreq(FRAME, 1 / SAMPLE_RATE)
_VOICE_BAND = (_FREQS >= 300) & (_FREQS <= 3400)


def pcm_levels(pcm: bytes) -> np.ndarray:
    """回傳每 10 毫秒的人聲頻帶音量 (dB)。"""
    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    count = len(samples) // FRAME
    if count == 0:
        return np.empty(0, dtype=np.float32)
    frames = samples[: count * FRAME].reshape(count, FRAME) * _WINDOW
    spectrum = np.fft.rfft(frames, axis=1)
    power = np.sum(np.abs(spectrum[:, _VOICE_BAND]) ** 2, axis=1) / (FRAME * FRAME / 4)
    return (10 * np.log10(power + 1e-10)).astype(np.float32)


def noise_floor(levels: np.ndarray) -> float:
    if len(levels) == 0:
        return MIN_FLOOR_DB
    return max(MIN_FLOOR_DB, float(np.median(levels)))


def _smooth(values: np.ndarray, width: int) -> np.ndarray:
    if len(values) < width:
        return values
    padded = np.pad(values, width // 2, mode="edge")
    return np.convolve(padded, np.ones(width) / width, mode="valid")[: len(values)]


def _runs(mask: np.ndarray) -> list[tuple[int, int, bool]]:
    if len(mask) == 0:
        return []
    edges = np.flatnonzero(np.diff(mask.astype(np.int8))) + 1
    bounds = [0, *edges.tolist(), len(mask)]
    return [(a, b, bool(mask[a])) for a, b in zip(bounds, bounds[1:])]


def speech_mask(levels: np.ndarray, floor_db: float) -> np.ndarray:
    """標出說話的片段。短於 0.25 秒的空隙視為字與字之間，不算停頓。"""
    mask = _smooth(levels, 5) > floor_db + SPEECH_MARGIN_DB
    for start, end, speaking in _runs(mask):  # 去掉碰撞、點擊等極短聲音
        if speaking and end - start < 6:
            mask[start:end] = False
    for start, end, speaking in _runs(mask):
        if not speaking and end - start < 25 and start > 0 and end < len(mask):
            mask[start:end] = True
    return mask


def analyze(levels: np.ndarray, floor_db: float) -> dict:
    """整理一段錄音的音量與停頓。"""
    mask = speech_mask(levels, floor_db)
    speech_seconds = float(mask.sum()) * FRAME_SECONDS
    pauses = [(b - a) * FRAME_SECONDS for a, b, speaking in _runs(mask) if not speaking]

    # 每次停頓最多算 1 秒，保留自然換氣，又不會因為換投影片被當成講太慢。
    rate_seconds = len(levels) * FRAME_SECONDS - sum(p - 1.0 for p in pauses if p > 1.0)

    per_second = []
    for start in range(0, len(levels), 100):
        voiced = levels[start : start + 100][mask[start : start + 100]]
        if len(voiced) >= 30:
            per_second.append(float(np.percentile(voiced, 75)))

    # 連續講多久沒有換氣（0.3 秒以上的停頓才算換氣）
    longest_stretch = current = 0.0
    for a, b, speaking in _runs(mask):
        length = (b - a) * FRAME_SECONDS
        current = 0.0 if not speaking and length >= 0.3 else current + length
        longest_stretch = max(longest_stretch, current)

    trailing = 0.0
    if len(mask) and not mask[-1]:
        trailing = pauses[-1]

    return {
        "speech_seconds": speech_seconds,
        "rate_seconds": rate_seconds,
        "loudness": float(np.median(per_second)) - floor_db if per_second else 0.0,
        "variation": float(np.std(per_second)) if len(per_second) > 1 else 0.0,
        "long_pauses": sum(1 for p in pauses if p > LONG_PAUSE_SECONDS),
        "longest_pause": max(pauses, default=0.0),
        "longest_stretch": longest_stretch,
        "trailing_silence": trailing,
    }
