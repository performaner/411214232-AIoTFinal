"""板子上的顯示：13×8 LED 矩陣、LED3（時間）、LED4（表現）。"""

import logging
import threading

from session import CALIBRATING, CALIBRATION_SECONDS, FINISHED, RUNNING, SCORING

logger = logging.getLogger(__name__)

WIDTH, HEIGHT = 13, 8
BRIGHT, DIM = 7, 1

ICONS = {
    "ok": ["....#...#....", "....#...#....", ".............", "...#.....#...", "....#...#....", ".....###....."],
    "gaze": ["....#####....", "..##.....##..", ".#...###...#.", ".#...###...#.", "..##.....##..", "....#####...."],
    "no_face": ["....####.....", "...#....#....", "........#....", "......##.....", ".............", "......#......"],
    "quiet": ["...#.....#...", "..##....###..", "####...#.#.#.", "####.....#...", "..##.....#...", "...#.....#..."],
    "fast": [".#...#...#...", "..#...#...#..", "...#...#...#.", "...#...#...#.", "..#...#...#..", ".#...#...#..."],
    "slow": ["...#...#...#.", "..#...#...#..", ".#...#...#...", ".#...#...#...", "..#...#...#..", "...#...#...#."],
    "silence": [".............", ".............", ".............", ".##..##..##..", ".##..##..##..", "............."],
    "no_audio": ["...#.....#...", "....#...#....", ".....#.#.....", ".....#.#.....", "....#...#....", "...#.....#..."],
}
IDLE_ICON = [".....###.....", ".....###.....", "...#.###.#...", "...#.###.#...", "...#.....#...", "....#####....", "......#......", "....#####...."]
DIGITS = {
    "0": "###|#.#|#.#|#.#|###", "1": ".#.|##.|.#.|.#.|###", "2": "###|..#|###|#..|###",
    "3": "###|..#|###|..#|###", "4": "#.#|#.#|###|..#|..#", "5": "###|#..|###|..#|###",
    "6": "###|#..|###|#.#|###", "7": "###|..#|..#|..#|..#", "8": "###|#.#|###|#.#|###",
    "9": "###|#.#|###|..#|###",
}

OFF, GREEN, YELLOW, RED = (0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)


def _rows(rows: list[str], top: int = 0, left: int = 0) -> list[list[int]]:
    grid = [[0] * WIDTH for _ in range(HEIGHT)]
    for y, row in enumerate(rows):
        for x, cell in enumerate(row):
            if cell == "#":
                grid[top + y][left + x] = BRIGHT
    return grid


def number(value: int) -> list[list[int]]:
    glyphs = [DIGITS[d].split("|") for d in str(value)]
    rows = [".".join(g[y] for g in glyphs) for y in range(5)]
    return _rows(rows, top=1, left=(WIDTH - len(rows[0])) // 2)


def render(status: dict, report: dict | None) -> tuple[bytes, tuple, tuple]:
    """回傳 (矩陣畫面, 時間燈顏色, 表現燈顏色)。"""
    state = status["state"]
    if state == CALIBRATING:
        left = max(1, int(CALIBRATION_SECONDS - status["elapsed"]) + 1)
        grid, time_led, status_led = number(min(left, int(CALIBRATION_SECONDS))), OFF, YELLOW
    elif state == RUNNING:
        grid = _rows(ICONS[status["advice"]])
        progress = status["elapsed"] / status["target"]
        lit = min(WIDTH, int(progress * WIDTH) + 1)
        grid[HEIGHT - 1] = [BRIGHT] * lit + [DIM] * (WIDTH - lit)
        time_led = RED if progress > 1 else YELLOW if progress >= 0.8 else GREEN
        status_led = GREEN if status["advice"] == "ok" else RED
    elif state == SCORING:
        grid, time_led, status_led = _rows(ICONS["silence"]), OFF, YELLOW
    elif state == FINISHED and report:
        total = report["total"]
        grid, time_led = number(total), OFF
        status_led = GREEN if total >= 80 else YELLOW if total >= 60 else RED
    else:
        grid, time_led, status_led = _rows(IDLE_ICON), OFF, OFF
    return bytes(v for row in grid for v in row), time_led, status_led


class Display:
    """在自己的執行緒更新 LED，微控制器沒有回應時也不會拖慢網頁和評分。"""

    RETRY_SECONDS = 5.0

    def __init__(self, bridge) -> None:
        self._bridge = bridge
        self._shown = (None, None, None)
        self._wanted: tuple | None = None
        self._changed = threading.Event()
        self.connected = False
        threading.Thread(target=self._run, daemon=True).start()

    def show(self, status: dict, report: dict | None) -> None:
        wanted = render(status, report)
        if wanted != self._wanted:
            self._wanted = wanted
            self._changed.set()

    def _run(self) -> None:
        while True:
            self._changed.wait()
            self._changed.clear()
            while not self._send(self._wanted):
                threading.Event().wait(self.RETRY_SECONDS)

    def _send(self, wanted: tuple) -> bool:
        """只傳送和上次不同的部分，成功時回傳 True。"""
        frame, time_led, status_led = wanted
        try:
            if frame != self._shown[0]:
                self._bridge.call("draw", frame, timeout=1)
            if time_led != self._shown[1]:
                self._bridge.call("set_time_led", *(120 * c for c in time_led), timeout=1)
            if status_led != self._shown[2]:
                self._bridge.call("set_status_led", *(bool(c) for c in status_led), timeout=1)
        except Exception as e:
            logger.warning("LED 顯示失敗：%s", e)
            self.connected = False
            self._shown = (None, None, None)
            return False
        self._shown = wanted
        self.connected = True
        return True
