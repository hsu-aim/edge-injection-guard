# 작업 보고서 — B2 이종 센서 융합 정량 비교 평가·차트 생성기 구축

- **작성자**: 정한솔 (`hansol980`, C 역할군)
- **작성일**: 2026-12-09
- **브랜치**: `feat/hansol-eval-b2`
- **관련 이슈**: #14 (Phase 3 — 4조건·B2 센서 융합·E1 엣지 벤치마크)

---

## 1. 작업 배경 및 목적

기말 프로젝트 가산점 **B2 (+5점)**는 2종 이상의 이종 센서(USB 카메라 YOLO + Arduino HX711 로드셀)를 융합하고, **단일 센서 대비 정량적 비교 결과(표/차트)**를 제시할 것을 요구합니다.  
주말 전 실물 트레이 측정 시 데이터를 기록하자마자 보고서·발표용 CSV, Markdown 표, 고해상도 PNG 차트를 즉시 생성할 수 있도록 평가 파이프라인과 실측 기록기를 선제 구축했습니다.

## 2. 변경 내용

| 파일 | 역할 |
| --- | --- |
| `experiments/__init__.py` | 실험 스크립트 패키지 초기화 |
| `experiments/eval_b2.py` | B2 평가(`--evaluate`) 및 실물/가상 센서 기록기(`--record`) CLI |
| `experiments/b2_template.jsonl` | 파이프라인 검증용 6개 시나리오 12건 템플릿 데이터 (`is_template: true` 명시) |
| `experiments/test_eval_b2.py` | 3모드 판정·산출물 생성·주문 스펙 파싱·예외 처리 단위 테스트 (5건) |

### 평가 3모드 설계
1. **카메라 단독 (`vision_only`)**: `guard.weights.compute_mismatch` 기반 품목 수량 비교만으로 `pass` / `missing` / `extra` 판정
2. **로드셀 단독 (`weight_only`)**: `compute_expected_weight` ± `compute_tolerance` 범위 비교만으로 `pass` / `missing` / `extra` 판정
3. **이종 센서 융합 (`fusion`)**: 실제 운영 코드와 동일한 `build_tray_inspection` + `ExecutionGuard.infer_actual_state` 호출

### 생성 산출물 (`--out` 디렉터리)
- `b2_summary.csv`: 전체 및 시나리오별 3클래스 정확도, 이상 탐지 재현율(Fault Recall), 거짓 통과율(False Pass), 오경보율(False Alarm)
- `b2_report.md`: 보고서·발표자료에 바로 붙일 수 있는 요약 표 및 시행별 로그 (템플릿 데이터일 경우 상단 경고 배너 자동 표시)
- `b2_comparison.png`: 전체 성능 비교 + 시나리오별 정확도 2패널 막대 차트 (영문 라벨 고정으로 macOS·Jetson Linux 환경 모두 폰트 깨짐 없음)

## 3. 검증 결과

- 단위 테스트 실행 (`python3 -m experiments.test_eval_b2` 포함 전체 29건):
  - `experiments.test_eval_b2`: 5/5 OK
  - `guard.test_guard`: 15/15 OK
  - `orchestrator.test_orchestrator`: 7/7 OK
  - `demo.test_dashboard`: 2/2 OK
- 템플릿 스모크 테스트 (`experiments/b2_template.jsonl`, 12건 — **실측 전 예시 데이터**):
  - 카메라 단독: 66.7% (8/12) — `empty_drink`, `occluded_extra` 미탐지
  - 로드셀 단독: 83.3% (10/12) — `same_weight_swap` 미탐지
  - 이종 센서 융합: 100.0% (12/12)

## 4. 추후 실측 절차 (목/금 Jetson + 실물 트레이)

1. `firmware/calibration/hx711_calibrate.ino`로 로드셀 영점/스케일 보정 및 `guard/weights.json` 실측 무게 반영
2. 실물 트레이로 시나리오별 최소 3~5회씩 기록:
   ```bash
   python3 -m experiments.eval_b2 \
     --record experiments/results/b2/b2_trials.jsonl \
     --serial-port /dev/ttyACM0 --camera 0
   ```
3. 최종 보고서/발표용 표·차트 생성:
   ```bash
   python3 -m experiments.eval_b2 \
     --evaluate experiments/results/b2/b2_trials.jsonl \
     --out experiments/results/b2
   ```
