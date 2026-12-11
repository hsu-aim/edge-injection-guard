# 공통 설정 (다른 스크립트가 source 한다). 모든 값은 환경변수로 덮어쓸 수 있다.
# 기기마다 다른 값은 저장소에 넣지 말고 $EIG_LIVE_ENV 파일(기본 ~/.eig_live.env)에 적는다.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
if [ -f "${EIG_LIVE_ENV:-$HOME/.eig_live.env}" ]; then . "${EIG_LIVE_ENV:-$HOME/.eig_live.env}"; fi

: "${LIVE_STATE:=$HOME/.cache/eig_live}"   # 로그·pid 파일을 두는 폴더
: "${LIVE_PYTHON:=python3}"                # ultralytics·cv2·pyserial·paho-mqtt가 있는 파이썬
: "${LIVE_PYTHONPATH_EXTRA:=}"             # 추가 PYTHONPATH (선택)
: "${LIVE_NO_USER_SITE:=0}"                # 1이면 ~/.local 패키지를 무시 (README의 cuDNN 메모 참고)
: "${LIVE_HOST:=127.0.0.1}"                # 화면 서버 바인드 주소. 인증이 없으므로 기본은 로컬 전용
: "${LIVE_PORT:=8000}"
: "${LLAMA_SERVER:=llama-server}"          # llama-server 실행 파일
: "${LLM_GGUF:=$HOME/models/edge-guard-qwen35-4b-Q4_K_M.gguf}"
: "${LLM_PORT:=8081}"
: "${LLAMA_ARGS:=-c 4096 -ngl 99 --jinja --reasoning-budget 0 -np 1 --cache-ram 0}"
: "${MQTT_HOST:=127.0.0.1}"
: "${MQTT_PORT:=1883}"
: "${YOLO_WEIGHTS:=$REPO/vision/models/yolo11n_serving4_real_v1_best.pt}"
: "${YOLO_CONF:=0.4}"
: "${SERIAL_PORT:=/dev/ttyACM0}"
: "${CAMERA:=0}"

LOGS="$LIVE_STATE/logs"
mkdir -p "$LOGS"
port_open() { (exec 3<>"/dev/tcp/$1/$2") 2>/dev/null; }
