# 작업 보고서: count_items에 bowl 추가

| 항목 | 내용 |
|---|---|
| 작업자 | 김민우 |
| 역할군 | A 비전·엣지 |
| 브랜치 | `feat/minwoo-bowl` |
| PR | (실물 그릇·Jetson 확인 후 작성) |
| 작업 기간 | 2026-12-09 ~ |

## 1. 작업 목표
- 이슈 #10: 1단계(COCO 사전학습) 서빙 트레이 검수에 맞춰 `count_items`가 `bowl`(장국·반찬 그릇 대용)까지 센다
- `docs/INTERFACE.md` 2절 계약(`{"cup", "bottle", "bowl"}`, 0개여도 키 유지)과 맞춘다. 지금 main의 `count_items`는 `cup`, `bottle`만 돌려줘서 `guard`·`orchestrator`와 합치면 `bowl` 키가 비어 있다

## 2. 작업 내용
- `vision/count_items.py`: `TARGETS`에 `45: "bowl"` 추가, docstring의 반환 형식 갱신
- 키 이름은 COCO 이름(`cup`, `bottle`, `bowl`)을 그대로 쓴다. `bottle → drink` 변환은 `guard/weights.json` 별칭이 맡는다 (PR #16)
- TensorRT 엔진은 다시 만들지 않는다. 엔진 출력에는 COCO 80종이 모두 들어 있고, 대상 품목 고르기(`classes=`)는 엔진 뒤 후처리에서 하므로 기존 FP32/FP16/INT8 엔진에서도 `bowl`이 그대로 나온다

## 3. 확인 방법

PC (CPU)
```bash
YOLO_WEIGHTS=vision/yolo11n.pt python -m vision.count_items --image vision/captures/angle45.png
YOLO_WEIGHTS=vision/yolo11n.pt python -m vision.count_items --camera 0 --save vision/captures/bowl_test.jpg   # 그릇·컵·병을 웹캠 앞에
```

Jetson + USB 카메라 (약 45° 거치)
```bash
source ~/s3030/venv/bin/activate
YOLO_WEIGHTS=vision/int8/yolo11n.engine python -m vision.count_items --camera 0 --save vision/captures/jetson_bowl.jpg
```

## 4. 결과
PC CPU, `yolo11n.pt`, 확신도 기준 0.4, 기존에 찍어 둔 사진

| 사진 | 결과 | 추가 전과 비교 |
|---|---|---|
| 약 45° 컵 | `{'cup': 1, 'bottle': 0, 'bowl': 0}`, 0.90 | 같음 |
| 웹캠 정면 컵 | `{'cup': 1, 'bottle': 0, 'bowl': 0}`, 0.92 | 같음 |
| 물건 없는 웹캠 사진 | 전부 0 | 같음 |
| 바로 위에서 찍은 컵 | 전부 0 (기준을 0.1로 낮추면 `bowl` 0.38, `cup` 0.27) | 같음 |

- `bowl`을 추가해도 기존 사진의 결과는 바뀌지 않았다
- 실제 그릇이 찍힌 사진은 아직 없어 `bowl` 검출 자체는 미확인 (7절)

## 5. 인터페이스 변경
- `count_items(frame)` 반환에 `"bowl"` 키 추가: `{"cup": int, "bottle": int, "bowl": int}`. `docs/INTERFACE.md`에 이미 적힌 형식으로 맞춘 것이라 문서 변경은 없다
- 영향받는 팀원: 정한솔(C, `orchestrator/vision_bridge.py`는 반환 dict를 그대로 쓰므로 코드 수정 불필요)

## 6. 문제와 해결 / 실패 사례
| 문제 | 원인 | 해결 |
|---|---|---|
| 위에서 찍은 컵이 `bowl` 0.38로 잡힘. 기준 0.4 바로 아래라 지금은 세지 않지만, 각도·조명에 따라 컵이 그릇 1개로 셀 수 있음 | COCO 학습 사진 속 컵은 대부분 옆에서 찍힘 | 카메라를 약 45°로 거치(이슈 #10)해 1단계를 안정화하고, 2단계 5종 전이학습(이슈 #15)에서 위쪽 각도 사진을 포함해 근본 해결 |

## 7. 남은 일
- [ ] 실물 그릇·컵·병을 함께 놓고 `bowl` 검출 확인 (학교에서 Jetson 확인 때 같이)
- [ ] Jetson + USB 카메라 약 45° 거치 상태에서 3종 실시간 검출 확인 (이슈 #10 완료 기준)
- [ ] 위 결과를 4절에 추가한 뒤 PR 작성
