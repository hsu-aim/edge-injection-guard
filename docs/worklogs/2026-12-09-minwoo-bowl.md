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
- `detect()`에 `agnostic_nms=True` 기본 적용: 같은 그릇에 `cup` 박스와 `bowl` 박스가 겹쳐 둘 다 남아 한 물건이 2개로 세지는 문제를 막는다 (4절). 호출 쪽에서 `agnostic_nms=False`로 끌 수 있다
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

실물 그릇 사진 9장 (폰, 4032x2268, 흰 밥공기 2개 + 손잡이 머그 + 뚜껑 있는 투명 병, 저장소에는 올리지 않음)

| 각도 | 놓은 것 (정답) | 겹침 정리 전 | 겹침 정리 후 (`agnostic_nms`) |
|---|---|---|---|
| 정면 0° | 그릇 1 | 그릇 1 ✅ | 그릇 1 ✅ |
| 45° | 그릇 1 | 컵 1 + 그릇 1 ❌ (한 그릇에 박스 2개) | 그릇 1 ✅ |
| 45° | 그릇 1 · 컵 1 · 병 1 | 컵 2 · 병 1 · 그릇 1 ❌ | 컵 2 · 병 1 · 그릇 0 ❌ (그릇을 컵으로) |
| 45° | 그릇 2 · 컵 1 | 컵 2 · 그릇 1 ❌ | 컵 2 · 그릇 1 ❌ (앞 그릇을 컵 0.68로) |
| 45° | 그릇 2 · 컵 1 | 컵 1 · 그릇 2 ✅ | 컵 1 · 그릇 2 ✅ |
| 90° | 그릇 1 | 0 ❌ (컵 0.38) | 0 ❌ |
| 90° | 그릇 1 · 컵 1 · 병 1 | 컵 2 · 그릇 1 ❌ (병뚜껑→컵, 머그→그릇, 그릇→컵) | 같음 ❌ |
| 90° | 그릇 2 · 컵 1 | 컵 3 · 그릇 1 ❌ | 컵 2 · 그릇 1 ❌ |
| 90° | 그릇 2 · 컵 1 | 컵 1 · 그릇 2 (개수만 맞고 머그↔그릇 이름이 바뀜) | 같음 |

- 개수가 맞은 사진: 정리 전 3/9 → 정리 후 4/9. 45°만 보면 1/4 → 2/4, 90°는 개수가 맞은 1장도 이름이 뒤바뀌어 사실상 0/4
- 손잡이 머그는 45°에서 항상 `cup` 0.94~0.95로 안정적. 흔들리는 것은 **흰 밥공기를 `cup`으로 보는 경우**
- 바로 위(90°)에서는 병뚜껑·머그·그릇이 모두 동그라미로 보여 사전학습 모델로는 구분이 안 된다

## 5. 인터페이스 변경
- `count_items(frame)` 반환에 `"bowl"` 키 추가: `{"cup": int, "bottle": int, "bowl": int}`. `docs/INTERFACE.md`에 이미 적힌 형식으로 맞춘 것이라 문서 변경은 없다
- 영향받는 팀원: 정한솔(C, `orchestrator/vision_bridge.py`는 반환 dict를 그대로 쓰므로 코드 수정 불필요)

## 6. 문제와 해결 / 실패 사례
| 문제 | 원인 | 해결 |
|---|---|---|
| 한 그릇에 `cup`·`bowl` 박스가 겹쳐 2개로 셈 | YOLO 기본 NMS는 같은 종류끼리만 겹친 박스를 지움 | `agnostic_nms=True`로 종류와 상관없이 겹친 박스는 하나만 남김 → 해결 |
| 45°에서도 흰 밥공기를 `cup`으로 봄 (2/4장) | COCO의 `cup`·`bowl`은 우리 소품처럼 작고 깊은 흰 그릇을 잘 구분하지 못함. 확신도 문턱이나 겹침 정리로는 이름을 바로잡을 수 없음 | 우리 소품(5종)으로 전이학습. 이 9장은 실물 시험 사진으로 그대로 쓴다 |
| 90°에서는 거의 전부 오인 | 위에서 보면 병뚜껑·컵·그릇이 모두 동그라미 | 카메라는 약 45°로 거치. 전이학습 데이터에도 위쪽 각도를 넣는다 |

## 7. 남은 일
- [x] 실물 그릇·컵·병을 함께 놓고 `bowl` 검출 확인 → 45°에서도 밥공기를 컵으로 보는 경우가 있어 사전학습만으로는 불안정
- [ ] 전이학습 시점 팀 논의 (1단계 시연이 cup/bowl 혼동에 흔들리므로 이슈 #15의 2단계를 앞당기는 안)
- [ ] Jetson + USB 카메라 약 45° 거치 상태에서 3종 실시간 검출 확인 (이슈 #10 완료 기준)
- [ ] 위 결과를 4절에 추가한 뒤 PR 작성
