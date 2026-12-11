# 2026-12-11 정한솔 — 실물 센서 자동 입력·미리보기 웹 대시보드 고도화

## 작업 내용
- `orchestrator/vision_bridge.py`: `CameraVisionBridge.count_items()`에서 추가 추론 없이 `detect()` 결과를 재사용해 YOLO 바운딩 박스 스냅샷(`last_annotated_jpeg`, 최대 너비 640px JPEG)을 함께 캐싱
- `demo/dashboard.py`:
  - `GET /api/sensors`: 실물 로드셀 무게(`weight_g`) + YOLO 검출 개수(`vision`) 즉시 조회
  - `GET /api/camera.jpg`: 최신 YOLO 바운딩 박스 촬영 스냅샷 제공
  - `POST /api/tare`: 웹 UI 원클릭 빈 트레이 영점(`TARE`) 설정
  - `--yolo-conf` CLI 인자 추가 (기본값 `0.5`)
- `demo/static/index.html`:
  - 실물 모드(`--serial-port` 실행 시)에서 수동 가상 슬라이더 대신 **실시간 트레이 센서(자동 입력) 패널** 표시 (실측 무게·YOLO 검출 배지·카메라 미리보기·`영점(TARE)`·`센서 읽기`·`3초 자동 갱신`)
  - 시연 장면 프리셋 / `기본 4종 세트` 버튼 클릭 시 주문서(주문 ID·품목·요청사항)만 자동 채우고, 트레이 측정값은 100% 실제 카메라·로드셀에서 자동 입력
- `demo/test_dashboard.py`: `/api/sensors`, `/api/tare`, `/api/camera.jpg`, `--yolo-conf` 단위 테스트 추가

## 검증
- `guard/test_guard.py`, `orchestrator/test_orchestrator.py`, `demo/test_dashboard.py`, `experiments/test_eval_b2.py` 전 항목 통과 확인
