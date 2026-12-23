"""歷次成績：存在板子上的 JSON 檔，只記錄分數，不存聲音、影像或逐字稿。"""

import json
import logging
import threading
from pathlib import Path

from scoring import SCORING_VERSION

logger = logging.getLogger(__name__)

FILE = Path(__file__).parent.parent / "data" / "history.json"
MAX_RECORDS = 200


class History:
    def __init__(self, path: Path = FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._records: list[dict] = []
        try:
            self._records = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            logger.warning("無法讀取歷次成績：%s", e)
            path.replace(path.with_suffix(".broken.json"))  # 保留原檔，避免被覆蓋

    def records(self) -> list[dict]:
        """只回傳使用目前評分標準的紀錄，不同標準的分數不能互相比較。"""
        with self._lock:
            return [r for r in self._records if r["version"] == SCORING_VERSION]

    def add(self, report: dict, now: float) -> None:
        record = {
            "version": SCORING_VERSION,
            "time": round(now),
            "duration": round(report["duration"]),
            "total": report["total"],
            "items": {item["key"]: item["score"] for item in report["items"]},
        }
        with self._lock:
            self._records = [*self._records, record][-MAX_RECORDS:]
            self._save()

    def clear(self) -> None:
        with self._lock:
            self._records = []
            self._save()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._path.with_suffix(".part")
        partial.write_text(json.dumps(self._records, ensure_ascii=False), encoding="utf-8")
        partial.replace(self._path)  # 寫完才取代，斷電也不會弄壞原檔
