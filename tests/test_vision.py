from pathlib import Path

import cv2
import numpy as np
import pytest
from vision import HeadPose

PHOTO = cv2.imread(str(Path(__file__).parent / "data" / "face.jpg"))
FACE_HEIGHT = 130  # 照片中臉的高度


def scene(face_height, center, brightness=1.0):
    """把臉縮小後放進 960×540 的畫面，模擬站得比較遠。"""
    scale = face_height / FACE_HEIGHT
    small = cv2.resize(PHOTO, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    image = np.full((540, 960, 3), 110, np.uint8)
    x = int(960 * center - small.shape[1] / 2)
    image[100 : 100 + small.shape[0], x : x + small.shape[1]] = small
    return cv2.imencode(".jpg", (image * brightness).astype(np.uint8))[1].tobytes()


@pytest.mark.parametrize("face_height", [130, 80, 50])
@pytest.mark.parametrize("center", [0.2, 0.5, 0.8])
@pytest.mark.parametrize("brightness", [1.0, 0.35])
def test_finds_small_and_dark_faces_quickly(face_height, center, brightness):
    vision = HeadPose()
    jpeg = scene(face_height, center, brightness)
    assert any(vision.detect(jpeg) for _ in range(4))
    face = vision.detect(jpeg)
    assert abs(face.yaw) < 8
    left, _, width, _ = face.box
    assert abs(left + width / 2 - center) < 0.06


def test_empty_room_has_no_face():
    vision = HeadPose()
    empty = cv2.imencode(".jpg", np.full((540, 960, 3), 110, np.uint8))[1].tobytes()
    assert not any(vision.detect(empty) for _ in range(5))
