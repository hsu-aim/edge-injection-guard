# 작업 보고서 — Jetson Docker 기반 `llama-server` 실행 스크립트 추가

- **작성자**: 정한솔 (`hansol980`, C 역할군)
- **작성일**: 2026-12-09
- **브랜치**: `feat/hansol-jetson-llm-script`
- **관련 이슈**: #13 (Phase 2 — 엣지 오케스트레이터 통합 및 Jetson 배포)

---

## 1. 작업 배경 및 목적

수업 실습 저장소(`bgloh/ai_iot/FunctionCalling/start_server.sh`)에서 이미 검증된 NVIDIA Jetson용 `llama.cpp` Docker 이미지(`ghcr.io/nvidia-ai-iot/llama_cpp:r36.4-tegra-aarch64-cu126-22.04`)를 재활용해, Jetson에서 별도의 소스 빌드 없이 우리 프로젝트의 Qwen3.5-4B QLoRA GGUF 모델을 한 줄 명령으로 띄울 수 있도록 실행 스크립트를 작성했습니다.

## 2. 변경 내용

- `llm/start_jetson_server.sh` (실행 권한 `+x`):
  - `ft`: 파인튜닝 Qwen3.5-4B Q4_K_M (`~/models/edge-guard-qwen35-4b-Q4_K_M-00001-of-00002.gguf` 또는 단일 파일 자동 감지, 포트 `8081`)
  - `ft-q8`: 파인튜닝 Qwen3.5-4B Q8_0 (3분할 또는 단일 파일 자동 감지, 포트 `8081`)
  - `base`: 원본 Qwen3.5-4B Q4_K_M (로컬 파일 우선, 없으면 `-hf unsloth/Qwen3.5-4B-GGUF:Q4_K_M`, 포트 `8080`)
  - `custom <파일경로> [포트]`: Colab 결과 등 임의의 GGUF 직접 실행
  - `status` / `logs` / `stop`: 상태·`/health`·로그 확인 및 종료
  - **안전 장치**:
    - 8GB Jetson OOM 방지를 위해 단일 컨테이너(`edge_llm`)로 기존 모델 종료 후 실행
    - 분할 GGUF 전 조각 존재 여부 사전 검사 및 누락 시 Release 다운로드 안내
    - `unknown model architecture` 오류 감지 시 최신 Docker 이미지 `docker pull` 안내 출력
    - `CTX_SIZE`, `NGL`, `IMAGE`, `MODEL_DIR`, `EXTRA_ARGS` 환경변수 오버라이드 지원

## 3. 검증 결과

- `bash -n llm/start_jetson_server.sh`: 문법 검사 통과 (0 errors)
- `--help` 출력 및 누락 조각 검사 동작 확인 (macOS)
- Jetson 실기 Docker 실행 확인은 목/금 Jetson 작업 시 진행 예정
