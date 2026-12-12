# 2026-12-12 정한솔 — 최종 제출 전 GitHub 저장소 정리 (최종 보고서 · README · .gitignore)

## 작업 내용
1. **`docs/FINAL_REPORT.md` 최종본 갱신**:
   - 12/10 초안의 `[실측 후 기입]` 9곳을 전부 12/11~12/12 실측 결과(5종/4종 YOLO 정확도·TensorRT 지연, B2 통제 16건·전체 30건, Jetson 실물 38건 응답시간·RAM, 부품 산정 총액 13,840원, 임계값 `0.6` 확정, 고정 체크포인트 warm-start 명시)로 교체
   - GitHub에서 바로 렌더링되도록 실물 조립 사진(`hw_real_setup.jpg`) 및 영수증·시중가 증빙(`receipt_loadcell_7900.jpg`, `price_lcd_5690.jpg`, `price_buzzer_250.jpg`)을 `docs/images/`에 배치하고 상대 경로 검증
2. **`README.md` 최신화**:
   - `demo/live_view/` 실시간 시연 화면 실행법, 5종 TensorRT 실측(`yolo_bench_20261210_122804.csv`), 1차 5종·2차 4종 전이학습 정확도, 12/11 Jetson 실물 38건 로그(`experiments/logs/2026-12-11-jetson-live-test/`), 단위 테스트 35건, Google Drive 공개 폴더 링크 반영
3. **루트 `.gitignore` 추가**:
   - `__pycache__/`, `*.py[cod]`, `.DS_Store`, `.venv/`, 대용량 모델(`.pt`/`.onnx`/`.engine`/`.gguf`/`.zip`), `firmware/cad/` 무시 규칙 추가

## 검증
- `docs/FINAL_REPORT.md` 및 `README.md` 내 모든 상대 이미지·파일 링크 실존 확인
- 전체 단위 테스트 35/35 + `dataset/validate_dataset.py` 1,050건 통과
