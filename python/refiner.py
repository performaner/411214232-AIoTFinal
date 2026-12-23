"""第二階段語音辨識：一句話講完後，用較大的 SenseVoice 模型重新辨識。

結果比即時辨識準確，支援中英夾雜並加上標點。模型約 230 MB，超過 GitHub 的檔案上限，
所以第一次執行時由板子下載。下載完成前先使用即時辨識的結果。
"""

import hashlib
import logging
import os
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2"
FOLDER = Path(__file__).parent / "models" / "asr-refine"
FILES = {
    "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    "tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
}
RETRY_SECONDS = (10, 30, 60)  # 下載失敗後的等待時間，之後固定用最後一個


class _Progress:
    """下載串流的外層，讀取時順便更新進度。"""

    def __init__(self, response, report) -> None:
        self._response, self._report = response, report
        self._total = int(response.headers.get("Content-Length") or 0)
        self._read = 0

    def read(self, size: int = -1) -> bytes:
        data = self._response.read(size)
        self._read += len(data)
        if self._total:
            self._report(self._read / self._total)
        return data


def download(folder: Path, report, url: str = URL, files: dict[str, str] = FILES) -> None:
    """邊下載邊解壓縮需要的檔案，並核對 SHA-256。"""
    folder.mkdir(parents=True, exist_ok=True)
    missing = {name for name in files if not (folder / name).exists()}
    if not missing:
        return
    with urllib.request.urlopen(url, timeout=60) as response:
        with tarfile.open(fileobj=_Progress(response, report), mode="r|bz2") as archive:
            for member in archive:
                name = os.path.basename(member.name)
                if not member.isfile() or name not in missing:
                    continue
                digest = hashlib.sha256()
                partial = folder / (name + ".part")
                source = archive.extractfile(member)
                with open(partial, "wb") as target:
                    while block := source.read(1 << 20):
                        digest.update(block)
                        target.write(block)
                if digest.hexdigest() != files[name]:
                    partial.unlink()
                    raise ValueError(f"{name} 下載不完整")
                partial.rename(folder / name)
                missing.discard(name)
    if missing:
        raise ValueError(f"下載檔缺少 {', '.join(sorted(missing))}")


class Refiner:
    """在背景準備模型。ready 為 True 之後才能呼叫 recognize。"""

    def __init__(self) -> None:
        self.ready = False
        self.message = "準備高精準度語音模型"
        self._recognizer = None
        threading.Thread(target=self._prepare, daemon=True).start()

    def _report(self, share: float) -> None:
        self.message = f"第一次使用，正在下載高精準度語音模型 {share:.0%}"

    def _download(self) -> None:
        """沒有網路或下載中斷時持續重試，之後連上網路就不必重新啟動 App。"""
        attempt = 0
        while True:
            try:
                return download(FOLDER, self._report)
            except Exception as e:  # 需要登入的 Wi-Fi 會回傳網頁，錯誤種類不固定
                logger.warning("語音模型下載失敗：%s", e)
                self.message = "板子連不到網路，還沒下載高精準度語音模型。現在可以先用即時辨識，連上網路後會自動下載"
                time.sleep(RETRY_SECONDS[min(attempt, len(RETRY_SECONDS) - 1)])
                attempt += 1

    def _prepare(self) -> None:
        self._download()
        try:
            self.message = "載入高精準度語音模型"
            # 降低這個執行緒的優先順序，模型的運算執行緒會沿用，校正逐字稿時才不會拖慢即時提醒。
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
            import sherpa_onnx

            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(FOLDER / "model.int8.onnx"),
                tokens=str(FOLDER / "tokens.txt"),
                num_threads=2,
                use_itn=True,
                language="zh",
            )
            self.ready = True
            self.message = ""
        except Exception as e:
            self.message = f"高精準度語音模型無法使用，改用即時辨識：{e}"

    def recognize(self, samples: np.ndarray, sample_rate: int) -> str:
        stream = self._recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        self._recognizer.decode_stream(stream)
        return stream.result.text.strip()
