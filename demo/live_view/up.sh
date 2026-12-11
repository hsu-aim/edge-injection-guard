#!/usr/bin/env bash
# MQTT 브로커(떠 있는 것이 없을 때만 임시 브로커) + llama-server + (있으면) tegrastats 기동
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"

if port_open "$MQTT_HOST" "$MQTT_PORT"; then
  echo "MQTT 브로커: 이미 떠 있는 것을 사용 ($MQTT_HOST:$MQTT_PORT)"
elif [ "$MQTT_HOST" = "127.0.0.1" ] || [ "$MQTT_HOST" = "localhost" ]; then
  (nohup setsid python3 -u "$HERE/mini_broker.py" "$MQTT_PORT" >> "$LOGS/broker.log" 2>&1 < /dev/null & echo $! > "$LIVE_STATE/broker.pid")
  echo "MQTT 브로커: 임시 브로커 기동 (127.0.0.1:$MQTT_PORT)"
else
  echo "MQTT 브로커 $MQTT_HOST:$MQTT_PORT 에 연결할 수 없음" >&2; exit 1
fi

health() { curl -sf -m 2 "http://127.0.0.1:$LLM_PORT/health" >/dev/null; }
if health; then
  echo "llama-server: 이미 떠 있는 것을 사용 (:$LLM_PORT)"
else
  [ -f "$LLM_GGUF" ] || { echo "GGUF 파일이 없음: $LLM_GGUF (LLM_GGUF로 지정)" >&2; exit 1; }
  command -v "$LLAMA_SERVER" >/dev/null || { echo "llama-server를 찾을 수 없음: $LLAMA_SERVER (LLAMA_SERVER로 지정)" >&2; exit 1; }
  # shellcheck disable=SC2086
  (nohup setsid "$LLAMA_SERVER" -m "$LLM_GGUF" --port "$LLM_PORT" $LLAMA_ARGS > "$LOGS/llama_server.log" 2>&1 < /dev/null & echo $! > "$LIVE_STATE/llama.pid")
  for i in $(seq 1 90); do
    health && { echo "llama-server: 기동 완료 (약 $((i * 2))초)"; break; }
    kill -0 "$(cat "$LIVE_STATE/llama.pid")" 2>/dev/null || { echo "llama-server가 종료됨. 로그: $LOGS/llama_server.log" >&2; tail -5 "$LOGS/llama_server.log" >&2; exit 1; }
    sleep 2
  done
  health || { echo "llama-server가 180초 안에 준비되지 않음. 로그: $LOGS/llama_server.log" >&2; exit 1; }
fi

if command -v tegrastats >/dev/null; then
  if [ ! -f "$LIVE_STATE/tegra.pid" ] || ! kill -0 "$(cat "$LIVE_STATE/tegra.pid")" 2>/dev/null; then
    (nohup setsid tegrastats --interval 2000 >> "$LOGS/tegrastats.log" 2>&1 < /dev/null & echo $! > "$LIVE_STATE/tegra.pid")
  fi
fi
