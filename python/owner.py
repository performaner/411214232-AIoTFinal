"""同時只讓一個網頁控制教練。網路短暫中斷時保留控制權，連回來就能繼續報告。"""

import threading
import time

GRACE_SECONDS = 30.0


class Owner:
    """client 是網頁自己產生的編號，重新連線後不變；sid 每次連線都不同。"""

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._client: str | None = None
        self._sid: str | None = None
        self._lost_at: float | None = None

    def claim(self, sid: str, client: str) -> bool:
        with self._lock:
            if self._client not in (None, client):
                return False
            # 換網路時，舊連線可能還沒逾時，所以同一個網頁可以直接接手。
            self._client, self._sid, self._lost_at = client, sid, None
            return True

    def owns(self, sid: str) -> bool:
        return sid == self._sid

    def disconnect(self, sid: str) -> None:
        with self._lock:
            if sid == self._sid:
                self._sid, self._lost_at = None, self._clock()

    def release_if_lost(self, keep: bool) -> bool:
        """斷線後釋放控制權，回傳是否釋放。keep 為 True 時先等 GRACE_SECONDS 秒。"""
        with self._lock:
            if self._lost_at is None or (keep and self._clock() - self._lost_at < GRACE_SECONDS):
                return False
            self._client = self._lost_at = None
            return True
