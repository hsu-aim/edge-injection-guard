# 작업 보고서 — 최종 보고서 초안 작성 및 README.md 필수 구성(§7.2) 전면 점검

- **작성자**: 정한솔 (`hansol980`, C 역할군)
- **작성일**: 2026-12-10
- **브랜치**: `docs/hansol-final-report-readme`

---

## 1. 작업 내용

기말 프로젝트 안내서(`지능형IoT통신시스템_2026_기말프로젝트_안내.pdf`)의 **7.1 최종 보고서 권장 목차(1~15절)**와 **7.2 README.md 필수 구성(1~8절)**을 기준으로 최종 보고서 초안을 작성하고 `README.md`를 전면 현행화했습니다.

### ① 최종 보고서 초안 (`docs/FINAL_REPORT.md`)
- 권장 목차 15개 절 전수 구성:
  1. 프로젝트 개요 (문제 정의, 3대 가설 H1~H3, 확정 4종 시나리오)
  2. 시스템 구조 (역할 분담, Mermaid 구조도, Arduino Uno 전체 결선도)
  3. 하드웨어 구성과 부품 구매 내역 (`20kg 로드셀 + HX711 = 7,900원`, 예산 2만 원 이내 + 로드셀 보정 `std=0.15g`·0.06% 교차 검증 + 최종 4종 확정 무게표 `main 451g / drink 383g / side_dish 156g / soup 27g`, 합계 `1,017g`)
  4. 전문가 모델 (YOLO11n 2단계 전략, Jetson TensorRT FP32/FP16/INT8 실측 지연 표 `26.06 → 4.64 ms`)
  5. LLM 오케스트레이터 (5개 도구, 전문가 모델 연동, `SYSTEM_PROMPT_DEFENDED`, `enable_thinking=false`)
  6. 커스텀 데이터셋 (1,050건 분할표, Data Leakage 0건, 멀티턴 샘플)
  7. Fine-tuning (Qwen3.5-4B QLoRA 설정, loss 수렴 `0.4555 → 0.0101`, float32 병합·GGUF Q4_K_M 변환)
  8. 엣지 배포 (Jetson 8GB 메모리 배분, Docker `start_jetson_server.sh` 프로세스 구조)
  9. 성능 평가 (파인튜닝 전후 `test` 200건 / `test_unseen` 50건 실측 표 + B2/Jetson E1 실측 기입란 명시)
  10. 강좌 이론·기술 매핑표 (R6, 10개 강좌 주제 매핑)
  11. AI 도구 활용 내역 (B1 +10점, 4단계 프롬프트 예시·검증·수정 기록 표)
  12. 한계 및 개선방안 (Q4_K_M 주문 조작 양자화 손실, 27g 경량 국 허용오차, Sim-to-Real, 8GB OOM 제약)
  13. 팀원별 역할·기여도(%) 및 동의 서명란
  14. GitHub repo & Release 주소
  15. 참고문헌 (IEEE 형식 7건 — 모두 실존·원문 확인된 문헌만 수록)

### ② `README.md` 필수 구성(§7.2) 감사 및 누락/구버전 항목 보완
| 항목 | 기존 `README.md` 문제점 | 수정 완료 내용 |
| --- | --- | --- |
| §1 시스템 구성 | JetPack 미기입, LLM 모델 "검토 중", "5kg 로드셀", "서보 검토 중", LCD 누락 | JetPack 6.2/L4T R36.4.4, Qwen3.5-4B QLoRA Q4_K_M, 20kg 로드셀 + 확정 4종 무게, I2C 1602 LCD 핀표 반영 |
| §3 전문가 모델 준비 | "추후 업데이트" 문구만 존재, 변환 명령 누락 | Drive 다운로드 경로 + `export_engines.sh` / `trtexec` / `yolo export` 명령 명시 |
| §4 LLM Fine-tuning | 데이터셋 규모가 구버전("약 600건")으로 남아있음 | 실제 구축 규모 **1,050건**(`700/100/200/50`)으로 일치 |
| §5 설치 · §6 실행 | 두 절이 합쳐져 있고 존재하지 않는 `./llm/run_servers.sh` 기재 | §5/§6 분리, venv·`pyserial`·`paho-mqtt`·`mosquitto`·Arduino 라이브러리 설치, `./llm/start_jetson_server.sh ft` 및 `demo.dashboard`·오프라인 Mock 실행 명령 완비 |
| §7 검증 방법 | 존재하지 않는 `experiments.run_all` 기재, 테스트 시나리오 표 누락 | **입력→전문가 모델→기대 함수 호출→기대 동작** 5종 시나리오 표, 30건 단위 테스트·1,050건 검증·YOLO 지연·B2 평가 명령 및 실측 결과 기재 |

## 2. 검증
- `README.md`에 기재된 단위 테스트 및 검증 명령 전체 실행 확인 (30/30 테스트 + `dataset/validate_dataset.py` 1,050건 통과)
