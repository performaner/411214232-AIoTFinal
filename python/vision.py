"""臉部分析：估算頭部轉向，所有運算都在板子上執行。

使用 Google MediaPipe Face Landmarker 的兩個模型：先找臉，再標出 478 個立體特徵點。
模型由 LiteRT 執行。App Lab 內建的 OpenCV 沒有 dnn 模組，所以不能用 cv2.dnn。
"""

import math
import threading
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np

MODELS = Path(__file__).parent / "models"
DETECTOR_SIZE = 128
LANDMARK_SIZE = 256
MIN_SCORE = 0.5
FACE_MARGIN = 1.5  # 裁切範圍是臉部框的幾倍

# 特徵點編號：額頭、下巴、影像左側臉緣、影像右側臉緣
TOP, CHIN, LEFT, RIGHT = 10, 152, 234, 454


def _anchors() -> np.ndarray:
    """偵測模型的 896 個參考點：16×16 格各 2 個，8×8 格各 6 個。"""
    points = [
        ((x + 0.5) / grid, (y + 0.5) / grid)
        for grid, repeat in ((16, 2), (8, 6))
        for y in range(grid)
        for x in range(grid)
        for _ in range(repeat)
    ]
    return np.array(points, dtype=np.float32) * DETECTOR_SIZE


def _tiles(width: int, height: int, share: float) -> list[tuple[int, int, int]]:
    """把畫面切成互相重疊的方塊 (x, y, 邊長)，邊長是畫面高度的 share 倍。"""
    size = int(height * share)
    columns = max(1, math.ceil((width - size) / (size * 0.65)) + 1)
    rows = max(1, math.ceil((height - size) / (size * 0.65)) + 1)
    return [
        (round((width - size) * c / max(1, columns - 1)), round((height - size) * r / max(1, rows - 1)), size)
        for r in range(rows)
        for c in range(columns)
    ]


def _brighten(image: np.ndarray) -> np.ndarray:
    """畫面太暗時提高亮度，讓模型比較容易找到臉。"""
    mean = float(image.mean())
    if mean >= 90:
        return image
    gamma = max(0.4, math.log(110 / 255) / math.log(max(mean, 2) / 255))
    table = (np.linspace(0, 1, 256) ** gamma * 255).astype(np.uint8)
    return cv2.LUT(image, table)


class _Model:
    """一個 TFLite 模型，輸出用名稱取得。"""

    def __init__(self, path: Path) -> None:
        from ai_edge_litert.interpreter import Interpreter

        self._net = Interpreter(str(path), num_threads=1)  # 其餘核心留給語音辨識
        self._net.allocate_tensors()
        self._input = self._net.get_input_details()[0]["index"]
        self._outputs = {d["name"]: d["index"] for d in self._net.get_output_details()}

    def run(self, rgb: np.ndarray) -> dict[str, np.ndarray]:
        self._net.set_tensor(self._input, rgb[np.newaxis].astype(np.float32))
        self._net.invoke()
        return {name: self._net.get_tensor(index) for name, index in self._outputs.items()}


class Face(NamedTuple):
    yaw: float  # 左右角度
    pitch: float  # 上下角度
    box: tuple[float, float, float, float]  # 臉的位置 (左, 上, 寬, 高)，以畫面寬高的比例表示


class HeadPose:
    """讀入 JPEG 畫面，找出臉的位置與朝向。

    偵測模型只看得清楚佔畫面較大的臉。所以先看上次找到臉的位置，找不到再看整個畫面，
    最後把畫面切成小塊放大來找，站得比較遠也能偵測。
    """

    TILES_PER_FRAME = 6  # 小方塊分幾張畫面輪流檢查，避免拖慢速度

    def __init__(self) -> None:
        self.error: str | None = None
        self._lock = threading.Lock()
        self._anchor = _anchors()
        self._last_face: tuple[int, int, int] | None = None
        self._next_tile = 0
        try:
            self._detector = _Model(MODELS / "face_detector.tflite")
            self._landmarker = _Model(MODELS / "face_landmarks_detector.tflite")
        except Exception as e:  # 模型出問題時，聲音分析仍然能用
            self.error = f"臉部模型無法載入：{e}"

    def detect(self, jpeg: bytes) -> Face | None:
        if self.error:
            return None
        image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return None
        with self._lock:
            found = self._locate(image)
        if found is None:
            return None
        points, (x, y), size = found
        height, width = image.shape[:2]
        side = size / FACE_MARGIN
        box = ((x - side / 2) / width, (y - side / 2) / height, side / width, side / height)
        return Face(*head_angles(points), tuple(float(v) for v in box))

    def _locate(self, image: np.ndarray) -> tuple[np.ndarray, np.ndarray, float] | None:
        """回傳 (478×3 特徵點, 臉的中心, 裁切邊長)。"""
        image = _brighten(image)
        for region in self._regions(image):
            face = self._find_face(image, region)
            points = None if face is None else self._read_points(image, *face)
            if points is not None:
                center, size, _ = face
                x, y = center
                side = int(size * 2)
                self._last_face = (int(x - side / 2), int(y - side / 2), side)
                return points, center, size
        self._last_face = None
        return None

    def _regions(self, image: np.ndarray):
        height, width = image.shape[:2]
        if self._last_face:
            yield self._last_face
        side = max(height, width)
        yield (width - side) // 2, (height - side) // 2, side
        yield from _tiles(width, height, 0.7)
        small = _tiles(width, height, 0.35)
        for i in range(self.TILES_PER_FRAME):
            yield small[(self._next_tile + i) % len(small)]
        self._next_tile = (self._next_tile + self.TILES_PER_FRAME) % len(small)

    def _find_face(self, image: np.ndarray, region: tuple[int, int, int]):
        """在指定方塊中找臉，回傳 (中心, 裁切邊長, 傾斜角度)。"""
        x, y, side = region
        scale = DETECTOR_SIZE / side
        fit = np.array([[scale, 0, -x * scale], [0, scale, -y * scale]], dtype=np.float32)
        small = cv2.warpAffine(image, fit, (DETECTOR_SIZE, DETECTOR_SIZE), flags=cv2.INTER_AREA)
        result = self._detector.run(small[:, :, ::-1] / 127.5 - 1.0)
        scores, boxes = result["classificators"], result["regressors"]

        best = int(np.argmax(scores))
        if scores.ravel()[best] < math.log(MIN_SCORE / (1 - MIN_SCORE)):
            return None
        box = boxes.reshape(896, 16)[best]
        center = (box[:2] + self._anchor[best]) / scale + (x, y)
        size = float(max(box[2:4])) / scale * FACE_MARGIN
        if size < 20:
            return None
        eyes = box[6:8] - box[4:6]
        return center, size, math.degrees(math.atan2(eyes[1], eyes[0]))

    def _read_points(self, image: np.ndarray, center: np.ndarray, size: float, roll: float) -> np.ndarray | None:
        # 以臉為中心轉正並放大到模型需要的尺寸
        turn = cv2.getRotationMatrix2D((float(center[0]), float(center[1])), roll, LANDMARK_SIZE / size)
        turn[:, 2] += LANDMARK_SIZE / 2 - center
        crop = cv2.warpAffine(image, turn, (LANDMARK_SIZE, LANDMARK_SIZE))
        result = self._landmarker.run(crop[:, :, ::-1] / 255.0)
        if float(result["Identity_1"].ravel()[0]) < MIN_SCORE:
            return None
        return result["Identity"].reshape(478, 3)


def head_angles(points: np.ndarray) -> tuple[float, float]:
    """用臉的左右緣、額頭和下巴構成的平面，算出臉的朝向。"""
    across = points[RIGHT] - points[LEFT]
    down = points[CHIN] - points[TOP]
    forward = np.cross(across, down)
    forward = forward / np.linalg.norm(forward)
    yaw = math.degrees(math.atan2(forward[0], forward[2]))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(forward[1])))))
    return yaw, pitch
