#!/usr/bin/env bash
# 터미널에서 주문 보내기: order.sh <평가셋 id>... | "note:<손님 요청사항>" | "staff:<직원 발화>"
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"
export LIVE_STATE MQTT_HOST MQTT_PORT
"${ORDER_PYTHON:-python3}" "$HERE/send_orders.py" "$@" 2>&1 | grep -v "Client is not connected"
