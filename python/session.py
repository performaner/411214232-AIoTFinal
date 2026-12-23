"""一次報告的流程：待機、校正、報告中、評分中、完成。"""

import threading
import time
from collections import deque

import numpy as np

from audio_analysis import analyze, noise_floor, pcm_levels
from fillers import count_fillers, find_fillers
from scoring import LONG_PAUSE_SECONDS, LOUD_FULL_DB, LOUD_ZERO_DB, RATE_RANGE, score_session

IDLE, CALIBRATING, RUNNING, SCORING, FINISHED = "idle", "calibrating", "running", "scoring", "finished"

CALIBRATION_SECONDS = 3.0
CHUNK_SECONDS = 0.2  # 必須和 assets/pcm-worklet.js 一致
RECENT_CHUNKS = 200  # 保留最近 40 秒的音量，比語速的 30 秒多，讓辨識有時間落後
LIVE_CHUNKS = 15  # 音量和停頓的提醒看最近 3 秒，必須大於 LONG_PAUSE_SECONDS
LOUD_HINT_DB = (LOUD_ZERO_DB + LOUD_FULL_DB) / 2  # 音量分數低於一半時提醒
GAZE_SECONDS = 2.5  # 視線的提醒看最近幾秒
RATE_SECONDS = 30  # 語速是最近 30 秒的平均。更短會因為換氣和停頓而誤差很大
MIN_RATE_SECONDS = 10  # 至少有這麼長的聲音才計算語速
RATE_TOLERANCE = 20  # 平均語速超出滿分範圍這麼多才提醒
ADVICE_SETTLE_SECONDS = 0.15  # 提醒要持續這麼久才改變，避免一閃而過
YAW_LIMIT = 25.0
PITCH_LIMIT = 20.0
STALE_SECONDS = 2.0
TRANSCRIPT_TAIL = 120  # 報告中只顯示最近的字

ADVICE = {
    "no_face": "鏡頭找不到你的臉",
    "gaze": "抬頭看觀眾",
    "quiet": "聲音再大一點",
    "fast": "講慢一點",
    "slow": "可以講快一點",
    "silence": "停頓有點久了",
    "no_audio": "收不到麥克風聲音",
}


class Session:
    def __init__(self, transcriber, clock=time.monotonic) -> None:
        self._transcriber = transcriber
        self._clock = clock
        self._lock = threading.RLock()
        self.state = IDLE
        self.target = 300.0
        self.report: dict | None = None
        self._recent = deque(maxlen=RECENT_CHUNKS)
        self._last_audio = self._last_frame = -1e9
        self._pose: tuple[float, float] | None = None
        self._reset()

    def _reset(self) -> None:
        self._started = 0.0
        self._floor: float | None = None
        self._base = (0.0, 0.0)
        self._calibration_audio: list[np.ndarray] = []
        self._calibration_poses: list[tuple[float, float]] = []
        self._audio: dict[int, np.ndarray] = {}
        self._gaze: list[tuple[float, bool | None]] = []  # None 代表找不到臉
        self._active: list[str] = []  # 顯示中的提醒，最新的在前面
        self._changing: dict[str, float] = {}  # 正要出現或消失的提醒，以及開始的時間

    # --- 控制 ---------------------------------------------------------------

    def start(self, target: float) -> None:
        with self._lock:
            self._reset()
            self.report = None
            self.target = min(3600.0, max(30.0, float(target)))
            self.state = CALIBRATING
            self._started = self._clock()

    def cancel(self) -> None:
        with self._lock:
            self.state = IDLE
            self._transcriber.cancel()
            self._reset()

    def finish(self) -> None:
        """結束報告並評分。會等語音辨識處理完最後幾秒，期間狀態為「評分中」。"""
        with self._lock:
            if self.state != RUNNING:
                return
            self.state = SCORING
            duration = self._clock() - self._started
            run = self._started
        self._transcriber.finish()
        with self._lock:
            if self.state != SCORING or self._started != run:  # 等待期間被取消
                return
            audio = analyze(self._levels(), self._floor)
            text = self._transcriber.text
            rate = fillers = None
            if not self._transcriber.error:
                rate = self._transcriber.words / max(1.0, audio["rate_seconds"]) * 60
                fillers = count_fillers(text)
            report = score_session(audio, rate, fillers, self._gaze_ratio(), duration, self.target)
            report["duration"] = duration
            report["timeline"] = self._timeline(duration)
            report["transcript"] = text
            report["fillers"] = find_fillers(text)
            report["words"] = self._transcriber.words
            report["audio_complete"] = len(self._audio) * CHUNK_SECONDS >= duration * 0.9 - 1
            self.report = report
            self.state = FINISHED

    def _gaze_ratio(self) -> float | None:
        """面向觀眾的時間比例。找不到臉也算沒有看觀眾，完全沒有鏡頭資料才回傳 None。"""
        if not self._gaze:
            return None
        return sum(facing is True for _, facing in self._gaze) / len(self._gaze)

    # --- 資料輸入 -----------------------------------------------------------

    def add_audio(self, seq: int, pcm: bytes) -> None:
        """seq 是片段編號。訊息可能不照順序到達，所以用編號排序。"""
        levels = pcm_levels(pcm)
        with self._lock:
            self._last_audio = self._clock()
            self._recent.append((seq, levels))
            if self.state == CALIBRATING:
                self._calibration_audio.append(levels)
            elif self.state == RUNNING:
                self._audio[seq] = levels
                self._transcriber.feed(seq, pcm)

    def add_pose(self, pose: tuple[float, float] | None, usable: bool = True) -> None:
        """usable 為 False 代表臉部模型無法使用，這時不列入評分。"""
        with self._lock:
            now = self._clock()
            self._last_frame = now
            self._pose = pose
            if self.state == CALIBRATING and pose:
                self._calibration_poses.append(pose)
            elif self.state == RUNNING and usable:
                self._gaze.append((now - self._started, None if pose is None else self._facing(pose)))

    # --- 狀態輸出 -----------------------------------------------------------

    def tick(self) -> dict:
        """推進流程並回傳目前狀態，由主迴圈定時呼叫。"""
        with self._lock:
            now = self._clock()
            elapsed = now - self._started
            if self.state == CALIBRATING and elapsed >= CALIBRATION_SECONDS:
                self._begin(now)
                elapsed = 0.0
            if self.state == RUNNING and elapsed > self.target * 1.5 + 60:
                threading.Thread(target=self.finish, daemon=True).start()

            has_audio = now - self._last_audio < STALE_SECONDS
            has_video = now - self._last_frame < STALE_SECONDS
            latest = [levels for _, levels in list(self._recent)[-2:] if len(levels)]
            text = self._transcriber.text
            status = {
                "state": self.state,
                "audio": has_audio,
                "video": has_video,
                "face": has_video and self._pose is not None,
                **self._volume(latest if has_audio else []),
                "transcript": text[-TRANSCRIPT_TAIL:],
                "fillers": len(find_fillers(text)),
                "lag": self._transcriber.lag,
                "pending": self._transcriber.pending,
                "elapsed": elapsed if self.state in (CALIBRATING, RUNNING) else 0.0,
                "target": self.target,
                "advice": "ok",  # LED 一次只能顯示一個，用最新的提醒
                "messages": [],  # 網頁同時顯示全部
                "rate": None,
            }
            if self.state == RUNNING:
                current, status["rate"] = self._advice(elapsed, has_audio, has_video)
                active = self._settle(current, elapsed)
                status["advice"] = active[0] if active else "ok"
                status["messages"] = [ADVICE[key] for key in active]
            return status

    def _begin(self, now: float) -> None:
        self._floor = noise_floor(np.concatenate(self._calibration_audio or [np.empty(0)]))
        if self._calibration_poses:
            yaw, pitch = np.median(np.array(self._calibration_poses), axis=0)
            self._base = (float(yaw), float(pitch))
        self._recent.clear()
        self._transcriber.begin()
        self.state = RUNNING
        self._started = now

    def _volume(self, latest: list[np.ndarray]) -> dict:
        """目前音量，以比環境音高多少 dB 表示，和評分使用相同標準。"""
        if not latest:
            return {"volume": None, "volume_zone": None}
        floor = self._floor
        if floor is None:  # 還沒校正，先用最近最安靜的部分當環境音
            floor = float(np.percentile(np.concatenate([levels for _, levels in self._recent]), 10))
        volume = max(0.0, float(np.percentile(np.concatenate(latest), 75)) - floor)
        zone = "quiet" if volume < LOUD_ZERO_DB else "low" if volume < LOUD_FULL_DB else "good"
        return {"volume": volume, "volume_zone": zone}

    def _facing(self, pose: tuple[float, float]) -> bool:
        return abs(pose[0] - self._base[0]) <= YAW_LIMIT and abs(pose[1] - self._base[1]) <= PITCH_LIMIT

    def _levels(self) -> np.ndarray:
        chunks = [self._audio[k] for k in sorted(self._audio)]
        return np.concatenate(chunks) if chunks else np.empty(0, dtype=np.float32)

    def _settle(self, current: set[str], elapsed: float) -> list[str]:
        """提醒的出現和消失都要持續一小段時間才生效。回傳目前的提醒，最新的在前面。"""
        for key in ADVICE:
            if (key in current) == (key in self._active):
                self._changing.pop(key, None)
            elif elapsed - self._changing.setdefault(key, elapsed) >= ADVICE_SETTLE_SECONDS:
                del self._changing[key]
                self._active.remove(key) if key in self._active else self._active.insert(0, key)
        return list(self._active)

    def _advice(self, elapsed: float, has_audio: bool, has_video: bool) -> tuple[set[str], float | None]:
        """目前所有需要調整的地方，以及目前語速。"""
        if not has_audio:
            return (set() if elapsed < STALE_SECONDS else {"no_audio"}), None
        if not self._recent:
            return set(), None
        chunks = [levels for _, levels in sorted(self._recent, key=lambda c: c[0])]
        rate = self._live_rate(chunks, RATE_SECONDS)
        latest_rate = self._live_rate(chunks, MIN_RATE_SECONDS)
        live = analyze(np.concatenate(chunks[-LIVE_CHUNKS:]), self._floor)
        if live["trailing_silence"] > LONG_PAUSE_SECONDS:
            return {"silence"}, rate

        found = set()
        gaze = [facing for t, facing in self._gaze if t > elapsed - GAZE_SECONDS]
        if has_video and len(gaze) >= 3:
            if sum(facing is not None for facing in gaze) < len(gaze) * 0.25:
                found.add("no_face")
            elif sum(facing is True for facing in gaze) < len(gaze) * 0.4:
                found.add("gaze")
        if live["speech_seconds"] >= 0.6 and live["loudness"] < LOUD_HINT_DB:
            found.add("quiet")
        # 平均超出範圍，而且最近 10 秒還沒改善才提醒，避免已經放慢了還一直說太快。
        if rate and latest_rate:
            if rate > RATE_RANGE[1] + RATE_TOLERANCE and latest_rate > RATE_RANGE[1]:
                found.add("fast")
            elif rate < RATE_RANGE[0] - RATE_TOLERANCE and latest_rate < RATE_RANGE[0]:
                found.add("slow")
        return found, rate

    def _live_rate(self, chunks: list[np.ndarray], seconds: float) -> float | None:
        """最近幾秒的平均語速。報告剛開始時，用已經有的聲音計算。"""
        # 辨識進度落後時，只看已經辨識完的聲音，字數和時間才會對得上。
        done = len(chunks) - round(self._transcriber.lag / CHUNK_SECONDS)
        count = min(done, round(seconds / CHUNK_SECONDS))
        if count < MIN_RATE_SECONDS / CHUNK_SECONDS:
            return None
        window = analyze(np.concatenate(chunks[done - count : done]), self._floor)
        words = self._transcriber.recent_words(count * CHUNK_SECONDS)
        if not words or window["speech_seconds"] < 3:
            return None
        return words / window["rate_seconds"] * 60

    def _timeline(self, duration: float) -> list[dict]:
        """每秒一筆，給報告頁畫圖。"""
        floor = self._floor or 0.0
        first = min(self._audio, default=0)
        per_second = round(1 / CHUNK_SECONDS)
        timeline = []
        for second in range(int(duration)):
            chunks = [self._audio.get(first + second * per_second + i) for i in range(per_second)]
            levels = [c for c in chunks if c is not None and len(c)]
            gaze = [f for t, f in self._gaze if second <= t < second + 1]
            timeline.append({
                "volume": max(0.0, float(np.percentile(np.concatenate(levels), 75)) - floor) if levels else None,
                "gaze": sum(map(bool, gaze)) / len(gaze) if gaze else None,
            })
        return timeline
