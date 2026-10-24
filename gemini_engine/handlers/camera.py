import cv2
import base64
from typing import Optional, Tuple
from ..media import BaseMediaHandler


class DefaultCameraHandler(BaseMediaHandler):
    def __init__(self, camera_id: int = 0, rate: float = 1.0):
        self.camera_id = camera_id
        self._rate = rate
        self.cap = cv2.VideoCapture(camera_id)

    @property
    def rate(self) -> float:
        return self._rate

    def get_chunk(self) -> Optional[Tuple[str, str]]:
        if not self.cap or not self.cap.isOpened():
            return None
        ret, frame = self.cap.read()
        if not ret:
            return None
        frame = cv2.resize(frame, (640, 480))
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
        return "image/jpeg", base64.b64encode(buffer).decode('utf-8')

    def close(self) -> None:
        if self.cap:
            self.cap.release()
