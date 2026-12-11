"""비전(YOLO) 브리지: A 역할군(vision/count_items.py) 연동 및 가상 비전 모드."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Mapping


class VisionBridge(ABC):
    """트레이 품목 개수 검출 인터페이스 (A -> C 계약)."""

    last_annotated_jpeg: bytes | None = None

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
        conf: float = 0.4,
    ) -> None:
        self.camera = camera
        self.image_path = image_path
        self.conf = conf
        self.last_annotated_jpeg: bytes | None = None

    def count_items(self) -> dict[str, int]:
        from vision.count_items import counts_from_result, detect, grab_frame

        if self.image_path is not None:
            import cv2  # type: ignore[import-not-found]

            frame = cv2.imread(self.image_path)
            if frame is None:
                raise FileNotFoundError(f"이미지를 읽을 수 없습니다: {self.image_path}")
        else:
            frame = grab_frame(self.camera)

        result = detect(frame, conf=self.conf)
        counts = counts_from_result(result)
        self._capture_annotated_jpeg(result)
        return {str(k): int(v) for k, v in counts.items()}

    def _capture_annotated_jpeg(self, result: object) -> None:
        """대시보드 실시간 미리보기용으로 YOLO 바운딩 박스 이미지를 JPEG 바이트로 저장한다."""
        try:
            import cv2  # type: ignore[import-not-found]

            annotated = result.plot()  # type: ignore[attr-defined]
            h, w = annotated.shape[:2]
            if w > 640:
                scale = 640.0 / float(w)
                annotated = cv2.resize(
                    annotated,
                    (640, max(1, int(round(h * scale)))),
                    interpolation=cv2.INTER_AREA,
                )
            ok, buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            if ok:
                self.last_annotated_jpeg = bytes(buf.tobytes())
        except Exception:
            # 미리보기 인코딩 실패가 검수 본 흐름을 깨지 않도록 무시한다.
            pass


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
