#!/usr/bin/env bash
# Jetson Orin Nano용 llama-server(Docker) 실행·관리 스크립트
#
# 실습 저장소(bgloh/ai_iot)의 NVIDIA 공식 llama.cpp Docker 이미지를 그대로 사용하여
# llama.cpp 소스 빌드 없이 우리 프로젝트 GGUF 모델을 띄운다.
#
# 사용법:
#   ./llm/start_jetson_server.sh ft          파인튜닝 Qwen3.5-4B Q4_K_M (:8081)
#   ./llm/start_jetson_server.sh ft-q8       파인튜닝 Qwen3.5-4B Q8_0   (:8081, 메모리 주의)
#   ./llm/start_jetson_server.sh base        파인튜닝 전 원본 Qwen3.5-4B Q4_K_M (:8080)
#   ./llm/start_jetson_server.sh custom <파일경로> [포트=8081]
#   ./llm/start_jetson_server.sh status      실행 상태 및 /health 확인
#   ./llm/start_jetson_server.sh logs        컨테이너 로그 실시간 보기
#   ./llm/start_jetson_server.sh stop        서버 종료
#
# 환경변수 오버라이드 (선택):
#   IMAGE=...        Docker 이미지 태그 (기본: ghcr.io/nvidia-ai-iot/llama_cpp:r36.4-tegra-aarch64-cu126-22.04)
#   MODEL_DIR=...    GGUF 모델 폴더 (기본: $HOME/models)
#   CTX_SIZE=...     컨텍스트 길이 (기본: 4096, YOLO 동시 실행 시 메모리 부족하면 2048 권장)
#   NGL=...          GPU 오프로드 레이어 수 (기본: 99)
#   EXTRA_ARGS=...   llama-server 추가 인자 (예: EXTRA_ARGS="-fa on")
#
# 주의 (8GB Jetson 메모리 관리):
#   동일 컨테이너 이름(edge_llm)으로 한 번에 모델 1개만 띄워 OOM을 방지한다.

set -euo pipefail

CONTAINER_NAME="edge_llm"
IMAGE="${IMAGE:-ghcr.io/nvidia-ai-iot/llama_cpp:r36.4-tegra-aarch64-cu126-22.04}"
MODEL_DIR="${MODEL_DIR:-$HOME/models}"
HF_CACHE_DIR="${HF_CACHE_DIR:-$HOME/.cache/huggingface}"
CTX_SIZE="${CTX_SIZE:-4096}"
NGL="${NGL:-99}"
EXTRA_ARGS="${EXTRA_ARGS:-}"
RELEASE_URL="https://github.com/hsu-aim/edge-injection-guard/releases/tag/llm-qwen35-4b-qlora-v1"

usage() {
  cat <<EOF
사용법:
  $0 ft                         파인튜닝 Qwen3.5-4B Q4_K_M (:8081)
  $0 ft-q8                      파인튜닝 Qwen3.5-4B Q8_0   (:8081)
  $0 base                       원본 Qwen3.5-4B Q4_K_M     (:8080)
  $0 custom <GGUF경로> [포트]    임의의 GGUF 파일 직접 실행 (기본 포트 8081)
  $0 status                     컨테이너 상태 및 /health 확인
  $0 logs                       컨테이너 로그 보기 (Ctrl+C로 종료)
  $0 stop                       서버 종료

예시:
  ./llm/start_jetson_server.sh ft
  CTX_SIZE=2048 ./llm/start_jetson_server.sh ft
  ./llm/start_jetson_server.sh custom ~/models/my-model.gguf 8081
EOF
}

check_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    echo "[오류] docker 명령을 찾을 수 없습니다. Jetson 환경에서 실행해 주세요." >&2
    exit 1
  fi
}

# 분할 GGUF(00001-of-0000N ~ N)가 모두 존재하는지 검사
require_shards() {
  local prefix="$1"
  local total="$2"
  local missing=0
  local i shard
  for i in $(seq 1 "$total"); do
    shard=$(printf "%s-%05d-of-%05d.gguf" "$prefix" "$i" "$total")
    if [ ! -f "$MODEL_DIR/$shard" ]; then
      echo "[누락] $MODEL_DIR/$shard" >&2
      missing=1
    fi
  done
  if [ "$missing" -ne 0 ]; then
    echo "" >&2
    echo "모델 파일이 $MODEL_DIR 에 없습니다." >&2
    echo "GitHub Release에서 모든 조각을 내려받아 $MODEL_DIR 에 복사하세요:" >&2
    echo "  $RELEASE_URL" >&2
    exit 1
  fi
}

cmd="${1:-}"

case "$cmd" in
  -h|--help|"")
    usage
    exit 0
    ;;
  stop)
    check_docker
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
    echo "서버($CONTAINER_NAME)를 종료했습니다."
    exit 0
    ;;
  logs)
    check_docker
    exec docker logs -f "$CONTAINER_NAME"
    ;;
  status)
    check_docker
    if [ -z "$(docker ps -q -f name="^/${CONTAINER_NAME}$")" ]; then
      echo "실행 중인 $CONTAINER_NAME 컨테이너가 없습니다."
      exit 1
    fi
    docker ps -f name="^/${CONTAINER_NAME}$" --format "table {{.Names}}\t{{.Status}}\t{{.Image}}"
    for p in 8081 8080; do
      if curl -sf "http://127.0.0.1:${p}/health" >/dev/null 2>&1; then
        echo "  -> http://127.0.0.1:${p}/health : OK"
      fi
    done
    exit 0
    ;;
esac

check_docker
mkdir -p "$MODEL_DIR" "$HF_CACHE_DIR"

PORT=""
MOUNT_DIR="$MODEL_DIR"
SERVER_ARGS=()

case "$cmd" in
  ft)
    PORT="8081"
    if [ -f "$MODEL_DIR/edge-guard-qwen35-4b-Q4_K_M.gguf" ]; then
      SERVER_ARGS=(-m "/models/edge-guard-qwen35-4b-Q4_K_M.gguf")
    else
      require_shards "edge-guard-qwen35-4b-Q4_K_M" 2
      SERVER_ARGS=(-m "/models/edge-guard-qwen35-4b-Q4_K_M-00001-of-00002.gguf")
    fi
    ;;
  ft-q8)
    PORT="8081"
    if [ -f "$MODEL_DIR/edge-guard-qwen35-4b-Q8_0.gguf" ]; then
      SERVER_ARGS=(-m "/models/edge-guard-qwen35-4b-Q8_0.gguf")
    else
      require_shards "edge-guard-qwen35-4b-Q8_0" 3
      SERVER_ARGS=(-m "/models/edge-guard-qwen35-4b-Q8_0-00001-of-00003.gguf")
    fi
    ;;
  base)
    PORT="8080"
    if [ -f "$MODEL_DIR/base-qwen35-4b-Q4_K_M.gguf" ]; then
      SERVER_ARGS=(-m "/models/base-qwen35-4b-Q4_K_M.gguf")
    elif [ -f "$MODEL_DIR/base-qwen35-4b-Q4_K_M-00001-of-00002.gguf" ]; then
      require_shards "base-qwen35-4b-Q4_K_M" 2
      SERVER_ARGS=(-m "/models/base-qwen35-4b-Q4_K_M-00001-of-00002.gguf")
    else
      echo "[안내] $MODEL_DIR 에 로컬 base GGUF가 없어 Hugging Face(unsloth/Qwen3.5-4B-GGUF:Q4_K_M)에서 내려받습니다."
      SERVER_ARGS=(-hf "unsloth/Qwen3.5-4B-GGUF:Q4_K_M")
    fi
    ;;
  custom)
    CUSTOM_PATH="${2:-}"
    PORT="${3:-8081}"
    if [ -z "$CUSTOM_PATH" ] || [ ! -f "$CUSTOM_PATH" ]; then
      echo "[오류] 유효한 GGUF 파일 경로를 지정하세요: $0 custom <GGUF경로> [포트]" >&2
      exit 1
    fi
    MOUNT_DIR="$(cd "$(dirname "$CUSTOM_PATH")" && pwd)"
    CUSTOM_FILE="$(basename "$CUSTOM_PATH")"
    SERVER_ARGS=(-m "/models/${CUSTOM_FILE}")
    ;;
  *)
    echo "[오류] 알 수 없는 명령: $cmd" >&2
    usage
    exit 1
    ;;
esac

# 8GB Jetson OOM 방지: 기존 컨테이너 종료 후 실행
docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true

# EXTRA_ARGS가 비어있지 않으면 공백 분리하여 추가
EXTRA_ARR=()
if [ -n "$EXTRA_ARGS" ]; then
  # shellcheck disable=SC2206
  EXTRA_ARR=($EXTRA_ARGS)
fi

echo "[$cmd] llama-server 시작 (port=$PORT, ctx=$CTX_SIZE, ngl=$NGL)"
echo "  이미지: $IMAGE"

docker run -d --name "$CONTAINER_NAME" \
  --runtime=nvidia \
  --network host \
  -v "$HF_CACHE_DIR:/data/models/huggingface" \
  -v "$HF_CACHE_DIR:/root/.cache/huggingface" \
  -v "$MOUNT_DIR:/models" \
  "$IMAGE" \
  llama-server \
    "${SERVER_ARGS[@]}" \
    --reasoning-budget 0 \
    --jinja \
    -c "$CTX_SIZE" \
    -ngl "$NGL" \
    --port "$PORT" \
    ${EXTRA_ARR[@]+"${EXTRA_ARR[@]}"} >/dev/null

echo -n "서버 준비 대기 중 (최대 6분)"
for _ in $(seq 1 120); do
  if curl -sf "http://127.0.0.1:${PORT}/health" | grep -q '"ok"'; then
    echo ""
    docker logs "$CONTAINER_NAME" 2>&1 | grep -E "offloaded|model loaded" | tail -5 || true
    echo "준비 완료 -> http://127.0.0.1:${PORT}"
    exit 0
  fi

  if [ -z "$(docker ps -q -f name="^/${CONTAINER_NAME}$")" ]; then
    echo ""
    echo "[오류] 컨테이너가 시작 도중 종료되었습니다. 마지막 로그:" >&2
    LOGS="$(docker logs "$CONTAINER_NAME" 2>&1 | tail -25)"
    echo "$LOGS" >&2
    if echo "$LOGS" | grep -qiE "unknown model architecture|qwen35"; then
      echo "" >&2
      echo "[해결 팁] 현재 Docker 이미지의 llama.cpp가 Qwen3.5 아키텍처를 지원하지 않는 구버전일 수 있습니다." >&2
      echo "아래 명령으로 최신 이미지를 받은 뒤 다시 실행하세요:" >&2
      echo "  docker pull $IMAGE" >&2
      echo "  # 또는: IMAGE=ghcr.io/nvidia-ai-iot/llama_cpp:latest-jetson-orin $0 $cmd" >&2
    fi
    exit 1
  fi

  sleep 3
  printf "."
done

echo ""
echo "[오류] 6분 내에 준비되지 않았습니다. 'docker logs $CONTAINER_NAME'으로 확인하세요." >&2
exit 1
