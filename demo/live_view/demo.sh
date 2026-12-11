#!/usr/bin/env bash
# 시연 전체 기동: up.sh + live.sh. 저울에 빈 트레이만 올린 상태에서 실행한다 (Uno가 재시작하며 영점을 잡는다).
set -euo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "$D/up.sh"
bash "$D/live.sh" "$@"
