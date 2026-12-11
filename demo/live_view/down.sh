#!/usr/bin/env bash
# up.sh / live.sh 가 띄운 프로세스만 pid 파일로 종료한다 (원래 떠 있던 브로커·LLM 서버는 건드리지 않는다).
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"
for n in orch llama broker tegra; do
  f="$LIVE_STATE/$n.pid"; [ -f "$f" ] || continue; p=$(cat "$f")
  if kill -0 "$p" 2>/dev/null; then kill -- "-$p" 2>/dev/null || kill "$p"; echo "stopped $n ($p)"; fi
  rm -f "$f"
done
