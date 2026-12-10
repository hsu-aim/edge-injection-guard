"""비전(YOLO) 브리지: A 역할군(vision/count_items.py) 연동 및 가상 비전 모드."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Mapping


class VisionBridge(ABC):
    """트레이 품목 개수 검출 인터페이스 (A -> C 계약)."""

    @abstractmethod
    def count_items(self) -> dict[str, int]:
        """현재 트레이 위 품목 개수를 반환한다."""


class CameraVisionBridge(VisionBridge):
    """실제 웹캠 또는 정적 이미지 파일에서 vision.count_items를 호출하는 브리지."""

    def __init__(
        self,
        *,
        camera: int = 0,
        image_path: str | None = None,
        conf: float = 0.20,
        frames: int = 7,
        min_votes: int = 2,
    ) -> None:
        self.camera = camera
        self.image_path = image_path
        self.conf = conf
        self.frames = frames
        self.min_votes = min_votes

    def count_items(self) -> dict[str, int]:
        from vision.count_items import count_items as yolo_count_items
        from vision.count_items import count_items_multi, grab_frames

        if self.image_path is not None:
            import cv2  # type: ignore[import-not-found]

            frame = cv2.imread(self.image_path)
            if frame is None:
                raise FileNotFoundError(f"이미지를 읽을 수 없습니다: {self.image_path}")
            counts = yolo_count_items(frame, conf=self.conf)
        else:
            frames = grab_frames(self.camera, n=self.frames)
            counts = count_items_multi(frames, conf=self.conf, min_votes=self.min_votes)

        return {str(k): int(v) for k, v in counts.items()}


class MockVisionBridge(VisionBridge):
    """카메라·YOLO 없이 파이프라인을 검증하기 위한 가상 비전 브리지."""

    def __init__(self, counts: Mapping[str, int] | None = None) -> None:
        self.counts: dict[str, int] = (
            {str(k): int(v) for k, v in counts.items()}
            if counts is not None
            else {"cup": 1, "bottle": 1, "bowl": 0}
        )

    def count_items(self) -> dict[str, int]:
        return dict(self.counts)
