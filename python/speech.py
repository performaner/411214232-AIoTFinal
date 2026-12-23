"""離線中文語音辨識：在板子上把聲音即時轉成繁體中文。

分成兩個階段，都不需要網路：
1. 串流式 Zipformer 小模型邊聽邊顯示文字，速度快。
2. 一句話講完後，由較準確的 SenseVoice 模型 (refiner.py) 重新辨識並取代。
"""

import heapq
import re
import threading
import time
from pathlib import Path

import numpy as np

MODEL = Path(__file__).parent / "models" / "asr"
SAMPLE_RATE = 16000
MAX_WAITING = 5  # 缺少的片段最多等 1 秒，之後就跳過
MIN_REFINE_SECONDS = 0.5
MAX_SENTENCE_SECONDS = 25.0

_WORDS = re.compile(r"[\u3400-\u9fff]|[A-Za-z]+|\d")
_UNKNOWN = re.compile(r"\s*<unk>\s*")
_NO_PUNCTUATION = re.compile(r"[\w\u3400-\u9fff]$")


def count_words(text: str) -> int:
    """中文一個字算一個，英文一個單字算一個。"""
    return len(_WORDS.findall(text))


def _is_quiet(audio: list[np.ndarray]) -> bool:
    """最後 0.4 秒是否比整句安靜很多。

    小模型聽不懂英文時會誤判成沒有聲音，所以斷句前要再確認一次，避免把句子切斷。
    """
    whole = float(np.sqrt(np.mean(np.concatenate(audio) ** 2)))
    tail = float(np.sqrt(np.mean(np.concatenate(audio[-2:]) ** 2)))
    return tail < whole * 0.25


class Transcriber:
    def __init__(self, refiner=None) -> None:
        self.error: str | None = None
        self._refiner = refiner
        self._ready = threading.Condition()
        self._reset()
        try:
            import sherpa_onnx
            from opencc import OpenCC

            self._convert = OpenCC("s2twp").convert  # 模型輸出簡體，轉成台灣用語
            self._recognizer = sherpa_onnx.OnlineRecognizer.from_zipformer2_ctc(
                tokens=str(MODEL / "tokens.txt"),
                model=str(MODEL / "model.int8.onnx"),
                num_threads=1,
                enable_endpoint_detection=True,
                rule1_min_trailing_silence=2.0,
                rule2_min_trailing_silence=0.8,
                rule3_min_utterance_length=20,
            )
        except Exception as e:  # 辨識出問題時，其他分析仍然能用
            self.error = f"語音辨識無法載入：{e}"
            return
        threading.Thread(target=self._stream_loop, daemon=True).start()
        threading.Thread(target=self._refine_loop, daemon=True).start()

    def _reset(self) -> None:
        self._active = False
        self._ending = False
        self._stream = None
        self._waiting: list[tuple[int, bytes]] = []
        self._next_seq: int | None = None
        self._sentences: list[str] = []
        self._partial = ""
        self._sentence_audio: list[np.ndarray] = []
        self._to_refine: list[tuple[int, np.ndarray]] = []
        self._refining = False
        self._done_words = 0
        self._seconds = 0.0
        self._history: list[tuple[float, float]] = [(0.0, 0)]  # (秒數, 累計字數)
        self._spans: list[tuple[int, int]] = []  # 每句話在 _history 的開始和結束位置

    # --- 控制 ---------------------------------------------------------------

    def begin(self) -> None:
        if self.error:
            return
        with self._ready:
            self._reset()
            self._stream = self._recognizer.create_stream()
            self._active = True

    def cancel(self) -> None:
        with self._ready:
            self._reset()

    def feed(self, seq: int, pcm: bytes) -> None:
        with self._ready:
            if self._active and not self._ending:
                heapq.heappush(self._waiting, (seq, pcm))
                self._ready.notify_all()

    def finish(self, timeout: float = 45.0) -> None:
        """等待剩下的聲音辨識完。超過 timeout 秒時，剩下的句子沿用即時辨識的結果。"""
        deadline = time.monotonic() + timeout
        with self._ready:
            self._ending = True
            self._ready.notify_all()
            while (self._active or self._to_refine or self._refining) and time.monotonic() < deadline:
                self._ready.wait(0.2)
            self._active = False
            self._to_refine.clear()

    # --- 結果 ---------------------------------------------------------------

    @property
    def text(self) -> str:
        with self._ready:
            parts = [s for s in (*self._sentences, self._partial) if s]
        joined = "".join(p + "，" if _NO_PUNCTUATION.search(p) else p for p in parts)
        return joined.removesuffix("，")

    @property
    def words(self) -> int:
        with self._ready:
            return sum(map(count_words, self._sentences)) + count_words(self._partial)

    @property
    def lag(self) -> float:
        """還沒即時辨識的聲音長度（秒）。"""
        with self._ready:
            return len(self._waiting) * 0.2

    @property
    def pending(self) -> int:
        """還在等第二階段校正的句數。"""
        with self._ready:
            return len(self._to_refine) + self._refining

    def recent_words(self, seconds: float) -> float | None:
        """最近幾秒辨識出的字數，辨識進度落後時回傳 None。"""
        with self._ready:
            start = self._seconds - seconds
            if start < -2:
                return None
            before = next((words for at, words in reversed(self._history) if at <= start), 0)
            return self._history[-1][1] - before

    # --- 第一階段：即時辨識 -------------------------------------------------

    def _take(self) -> tuple[object, bytes | None]:
        """依編號順序取出下一段聲音。回傳 (stream, None) 代表已經全部取完。"""
        with self._ready:
            while True:
                if self._active:
                    while self._waiting and self._next_seq is not None and self._waiting[0][0] < self._next_seq:
                        heapq.heappop(self._waiting)  # 太晚到的片段
                    in_order = self._waiting and self._waiting[0][0] == self._next_seq
                    if self._waiting and (in_order or self._ending or len(self._waiting) >= MAX_WAITING):
                        seq, pcm = heapq.heappop(self._waiting)
                        self._next_seq = seq + 1
                        return self._stream, pcm
                    if self._ending:
                        return self._stream, None
                self._ready.wait()

    def _stream_loop(self) -> None:
        while True:
            stream, pcm = self._take()
            last = pcm is None
            samples = (
                np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
                if last
                else np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
            )
            stream.accept_waveform(SAMPLE_RATE, samples)
            if last:
                stream.input_finished()
            while self._recognizer.is_ready(stream):
                self._recognizer.decode_stream(stream)
            raw = _UNKNOWN.sub(" ", self._recognizer.get_result(stream)).strip()
            sentence_done = last or (self._recognizer.is_endpoint(stream) and self._can_cut(samples))
            if sentence_done and not last:
                self._recognizer.reset(stream)
            self._store(stream, self._convert(raw), samples, sentence_done, last)

    def _can_cut(self, samples: np.ndarray) -> bool:
        with self._ready:
            audio = [*self._sentence_audio, samples]
        return _is_quiet(audio) or sum(map(len, audio)) >= MAX_SENTENCE_SECONDS * SAMPLE_RATE

    def _store(self, stream, text: str, samples: np.ndarray, sentence_done: bool, last: bool) -> None:
        with self._ready:
            if stream is not self._stream:  # 使用者已經取消或重新開始
                return
            self._seconds += len(samples) / SAMPLE_RATE
            self._sentence_audio.append(samples)
            self._partial = text
            words = self._done_words + count_words(text)
            self._history.append((self._seconds, words))
            if sentence_done:
                audio = np.concatenate(self._sentence_audio)
                if text and self._refiner and self._refiner.ready and len(audio) >= MIN_REFINE_SECONDS * SAMPLE_RATE:
                    self._to_refine.append((len(self._sentences), audio))
                self._sentences.append(text)
                self._spans.append((self._spans[-1][1] if self._spans else 0, len(self._history) - 1))
                self._sentence_audio = []
                self._partial = ""
                self._done_words = words
            if last:
                self._active = False
            self._ready.notify_all()

    # --- 第二階段：整句重新辨識 ---------------------------------------------

    def _refine_loop(self) -> None:
        while True:
            with self._ready:
                while not self._to_refine:
                    self._ready.wait()
                index, audio = self._to_refine.pop(0)
                stream = self._stream
                self._refining = True
            try:
                text = self._convert(self._refiner.recognize(audio, SAMPLE_RATE))
            except Exception:
                text = ""  # 保留即時辨識的結果
            with self._ready:
                self._refining = False
                if stream is self._stream and text:
                    self._correct_history(index, count_words(text))
                    self._sentences[index] = text
                self._ready.notify_all()

    def _correct_history(self, index: int, words: int) -> None:
        """用較準確的字數修正即時語速，例如小模型漏掉的英文。"""
        start, end = self._spans[index]
        base = self._history[start][1]
        old = self._history[end][1] - base
        if old <= 0:
            return
        for i in range(start + 1, len(self._history)):
            at, total = self._history[i]
            total = base + (total - base) * words / old if i <= end else total + words - old
            self._history[i] = (at, total)
        self._done_words += words - old
