import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

# 板子內建的 OpenCV 沒有 dnn 模組，測試時也拿掉，避免誤用。
if hasattr(cv2, "dnn"):
    del cv2.dnn
