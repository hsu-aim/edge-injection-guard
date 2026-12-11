#!/usr/bin/env bash
# 실시간 화면 + 오케스트레이터(MQTT 대기 모드) 기동. 이미 떠 있으면 이 스크립트가 띄운 것만 내리고 교체한다.
# 시리얼 포트를 열면 Uno가 재시작하며 영점을 다시 잡는다. 영점·LCD를 유지하려면 KEEP_TARE=1 로 실행한다.
# 뒤에 붙인 인자는 orchestrator.main 으로 그대로 넘어간다 (예: live.sh --guard off --condition C2).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"

[ -f "$YOLO_WEIGHTS" ] || { echo "YOLO 가중치가 없음: $YOLO_WEIGHTS (YOLO_WEIGHTS로 지정)" >&2; exit 1; }
[ -e "$SERIAL_PORT" ] || { echo "시리얼 포트가 없음: $SERIAL_PORT (SERIAL_PORT로 지정)" >&2; exit 1; }

if [ "${KEEP_TARE:-0}" = "1" ]; then stty -F "$SERIAL_PORT" -hupcl; else stty -F "$SERIAL_PORT" hupcl 2>/dev/null || true; fi
if [ -f "$LIVE_STATE/orch.pid" ] && kill -0 "$(cat "$LIVE_STATE/orch.pid")" 2>/dev/null; then
  p=$(cat "$LIVE_STATE/orch.pid"); kill -- "-$p" 2>/dev/null || kill "$p"; sleep 2
fi

export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 YOLO_WEIGHTS LIVE_HOST LIVE_PORT
export PYTHONPATH="$REPO${LIVE_PYTHONPATH_EXTRA:+:$LIVE_PYTHONPATH_EXTRA}"
if [ "$LIVE_NO_USER_SITE" = "1" ]; then export PYTHONNOUSERSITE=1; fi

cd "$REPO"
: > "$LOGS/orchestrator.log"
(nohup setsid "$LIVE_PYTHON" "$HERE/live_run.py" "$LOGS" \
    --llm-port "$LLM_PORT" --guard on --prompt-mode defended --condition C4 \
    --serial-port "$SERIAL_PORT" --camera "$CAMERA" --yolo-conf "$YOLO_CONF" \
    --mqtt-host "$MQTT_HOST" --mqtt-port "$MQTT_PORT" --guard-log "$LOGS/guard.jsonl" "$@" \
    >> "$LOGS/orchestrator.log" 2>&1 < /dev/null & echo $! > "$LIVE_STATE/orch.pid")
for _ in $(seq 1 60); do
  grep -q "대기 중" "$LOGS/orchestrator.log" 2>/dev/null && break
  kill -0 "$(cat "$LIVE_STATE/orch.pid")" 2>/dev/null || { echo "오케스트레이터가 종료됨. 로그: $LOGS/orchestrator.log" >&2; tail -15 "$LOGS/orchestrator.log" >&2; exit 1; }
  sleep 1
done
tail -3 "$LOGS/orchestrator.log"
echo "화면: http://$LIVE_HOST:$LIVE_PORT   ·   터미널 로그: tail -f $LOGS/live.log"
