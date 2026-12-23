"""評分規則。所有門檻都集中在這個檔案，想調整評分標準只要改這裡。"""

import math

SCORING_VERSION = 1  # 修改評分標準時加 1，新舊標準的成績就不會混在一起比較

WEIGHTS = {"gaze": 25, "rate": 15, "volume": 15, "pause": 15, "filler": 15, "time": 15}
NAMES = {
    "gaze": "看觀眾", "rate": "語速", "volume": "音量", "pause": "停頓", "filler": "贅詞", "time": "時間控制",
}

GAZE_CURVE = ((0.4, 0.0), (0.6, 0.3), (0.8, 0.65), (0.95, 1.0))  # (面向觀眾的時間比例, 得分比例)
RATE_RANGE = (160, 220)  # 滿分的每分鐘字數
RATE_ZERO = (90, 320)  # 低於或高於這個範圍為 0 分
LOUD_FULL_DB = 25.0  # 比環境噪音高多少為滿分
LOUD_ZERO_DB = 12.0
VARIATION_FULL_DB = 3.0  # 每秒音量的標準差，越小越穩定
VARIATION_ZERO_DB = 9.0
LONG_PAUSE_SECONDS = 2.0
LONG_PAUSES_PER_MINUTE_ZERO = 3.0  # 平均每分鐘空白這麼多次為 0 分
STRETCH_FULL_SECONDS = 15.0  # 連續說話多久應該換氣
STRETCH_ZERO_SECONDS = 45.0
FILLERS_PER_MINUTE_FULL = 2.0  # 每分鐘的贅詞次數
FILLERS_PER_MINUTE_ZERO = 10.0
MIN_SPEECH_SECONDS = 5.0  # 說話太少時，聲音項目不給分


def _ramp(value: float, zero: float, full: float) -> float:
    return min(1.0, max(0.0, (value - zero) / (full - zero)))


def _gaze(ratio: float) -> float:
    """依 GAZE_CURVE 各點之間按比例計算。"""
    if ratio <= GAZE_CURVE[0][0]:
        return 0.0
    for (x0, y0), (x1, y1) in zip(GAZE_CURVE, GAZE_CURVE[1:]):
        if ratio <= x1:
            return y0 + (y1 - y0) * (ratio - x0) / (x1 - x0)
    return 1.0


def _rate(rate: float) -> float:
    low, high = RATE_RANGE
    if rate < low:
        return _ramp(rate, RATE_ZERO[0], low)
    return _ramp(rate, RATE_ZERO[1], high) if rate > high else 1.0


def _pause(audio: dict, duration: float) -> float:
    """空白次數和換氣各占一部分，兩者相乘，任何一項很差都拿不到高分。"""
    per_minute = audio["long_pauses"] / max(1.0, duration / 60)
    silence = _ramp(per_minute, LONG_PAUSES_PER_MINUTE_ZERO, 0.0)
    return silence * _ramp(audio["longest_stretch"], STRETCH_ZERO_SECONDS, STRETCH_FULL_SECONDS)


def time_tolerance(target: float) -> tuple[float, float]:
    """回傳 (滿分誤差, 零分誤差) 秒數：目標時間的 5% 與 30%，最多 15 秒與 60 秒。"""
    return max(3.0, min(15.0, target * 0.05)), min(60.0, target * 0.3)


def score_session(
    audio: dict,
    rate: float | None,
    fillers: dict[str, int] | None,
    gaze_ratio: float | None,
    duration: float,
    target: float,
) -> dict:
    """算出各項分數與建議。rate、fillers 或 gaze_ratio 為 None 代表沒有資料，該項不計分。"""
    filler_rate = sum((fillers or {}).values()) / max(1.0, duration / 60)
    enough = audio["speech_seconds"] >= MIN_SPEECH_SECONDS
    full, zero = time_tolerance(target)
    diff = duration - target

    ratios = {
        "gaze": None if gaze_ratio is None else _gaze(gaze_ratio),
        "rate": None if rate is None else _rate(rate) if enough else 0.0,
        "volume": (
            0.7 * _ramp(audio["loudness"], LOUD_ZERO_DB, LOUD_FULL_DB)
            + 0.3 * _ramp(audio["variation"], VARIATION_ZERO_DB, VARIATION_FULL_DB)
            if enough
            else 0.0
        ),
        "pause": _pause(audio, duration) if enough else 0.0,
        "filler": (
            None
            if fillers is None
            else _ramp(filler_rate, FILLERS_PER_MINUTE_ZERO, FILLERS_PER_MINUTE_FULL) if enough else 0.0
        ),
        "time": _ramp(abs(diff), zero, full),
    }
    details = {
        "gaze": "沒有鏡頭資料，這項不計分" if gaze_ratio is None else f"{gaze_ratio:.0%} 的時間面向觀眾",
        "rate": "語音辨識沒有啟用，這項不計分" if rate is None else f"每分鐘約 {rate:.0f} 字",
        "volume": f"比環境音高 {audio['loudness']:.0f} dB",
        "pause": f"超過 {LONG_PAUSE_SECONDS:.0f} 秒的空白 {audio['long_pauses']} 次，最長連續講 {audio['longest_stretch']:.0f} 秒",
        "filler": "語音辨識沒有啟用，這項不計分" if fillers is None else _describe_fillers(fillers, filler_rate),
        "time": f"目標 {_clock(target)}，實際 {_clock(duration)}",
    }
    if not enough:
        details.update({k: "說話時間太短，無法評分" for k in ("rate", "volume", "pause", "filler")})

    items = [
        {
            "key": key,
            "name": NAMES[key],
            "max": weight,
            "score": None if ratios[key] is None else round(ratios[key] * weight),
            "detail": details[key],
        }
        for key, weight in WEIGHTS.items()
    ]
    scored = [i for i in items if i["score"] is not None]
    total = math.floor(sum(i["score"] for i in scored) / sum(i["max"] for i in scored) * 100 + 0.5)
    return {"total": total, "items": items, "enough": enough, "tips": _tips(ratios, audio, rate, fillers, diff, enough)}


def _describe_fillers(fillers: dict[str, int], per_minute: float) -> str:
    if not fillers:
        return "沒有偵測到贅詞"
    listed = "、".join(f"{word} {count} 次" for word, count in fillers.items())
    return f"{listed}，平均每分鐘 {per_minute:.1f} 次"


def _clock(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _tips(
    ratios: dict, audio: dict, rate: float | None, fillers: dict[str, int] | None, diff: float, enough: bool
) -> list[str]:
    """挑出失分最多的項目，最多給三個建議。"""
    if not enough:
        return ["這次幾乎沒有收到說話聲。請確認瀏覽器選對麥克風，並靠近一點再試一次。"]
    text = {
        "gaze": "多抬頭看觀眾。可以在每一頁投影片講完重點時，停下來看一圈再換頁。",
        "rate": (
            "講得偏快。遇到專有名詞和數字時放慢，讓聽眾跟得上。"
            if rate and rate > RATE_RANGE[1]
            else "講得偏慢。先把每頁的第一句話背熟，可以減少邊想邊講。"
        ),
        "volume": (
            "聲音偏小。試著對最後一排的人說話，或靠近麥克風。"
            if audio["loudness"] < LOUD_FULL_DB
            else "音量忽大忽小。句子結尾也要維持和開頭一樣的音量。"
        ),
        "pause": (
            "有幾次空白太久。先準備好換頁時的銜接句。"
            if audio["long_pauses"]
            else "連續講太久沒有停頓。每講完一個重點，停一秒讓聽眾消化。"
        ),
        "filler": f"「{next(iter(fillers or {}), '然後')}」說得太多。想不到下一句時，先停一下，不要用贅詞填補。",
        "time": (
            "超過時間了。挑一頁最不重要的內容刪掉。"
            if diff > 0
            else "太早結束。可以多補一個例子或實際展示。"
        ),
    }
    lost = {k: (1 - r) * WEIGHTS[k] for k, r in ratios.items() if r is not None and r < 0.9}
    ordered = sorted(lost, key=lost.get, reverse=True)[:3]
    return [text[k] for k in ordered] or ["各項表現都很好，維持這個節奏就可以上台了。"]
