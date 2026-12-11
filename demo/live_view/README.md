# 실시간 시연 화면 (MQTT 대기 모드)

오케스트레이터를 **MQTT 대기 모드 그대로** 돌리면서, 카메라 YOLO 인식·로드셀 무게·MQTT 메시지·LLM 함수 호출을 한 화면과 터미널 로그로 실시간으로 보여 주는 시연·테스트 도구입니다. `orchestrator/` 코드는 고치지 않고 실행 시점에 브리지와 로그 지점만 바꿔 끼웁니다.

시연 시나리오 4개와 실행 순서(1~6단계)는 [`DEMO_GUIDE.md`](DEMO_GUIDE.md)에 있습니다.

`demo/dashboard.py`와의 차이는 다음과 같습니다.

| | `demo/dashboard.py` | `demo/live_view/` |
|---|---|---|
| 주문 경로 | 웹 폼 → HTTP `/api/inspect` | 주문 JSON → MQTT `edge_guard/orders` → 오케스트레이터 |
| 카메라 | 검수할 때 찍은 스냅샷 | 계속 켜 둔 영상(MJPEG) + 검수 시점 스냅샷 |
| 무게 | 버튼 또는 3초 갱신 | 0.6초마다 갱신 |
| 진행 표시 | 검수가 끝난 뒤 결과 | LLM 턴·함수 호출·MQTT 메시지를 처리되는 대로 표시 |
| 터미널 | 없음 | `live.log`에 같은 내용이 색으로 흐름 |

## 구성

| 파일 | 역할 |
|---|---|
| `demo.sh` | 전체 기동 (`up.sh` + `live.sh`) |
| `up.sh` | MQTT 브로커(떠 있는 것이 없을 때만 임시 브로커) + `llama-server` + (있으면) `tegrastats` |
| `live.sh` | 실시간 화면 + 오케스트레이터. 다시 실행하면 교체 |
| `down.sh` | 위 스크립트가 띄운 프로세스만 종료 |
| `order.sh` / `send_orders.py` | 터미널에서 주문 보내기 (평가셋 id 또는 자유 문장) |
| `live_run.py` / `live.html` | 화면 서버와 런타임 패치 |
| `scenarios.json` | 화면의 시나리오 버튼 (주문 JSON + 준비할 트레이 상태) |
| `mini_broker.py` | mosquitto가 없을 때 쓰는 최소 MQTT 3.1.1 브로커 (127.0.0.1 전용) |
| `config.sh` | 공통 설정. 환경변수 또는 `~/.eig_live.env`로 덮어씀 |
| `DEMO_GUIDE.md` | 시연 시나리오 4개와 실행 순서 |

## 실행

필요한 것: Arduino(트레이 컨트롤러 펌웨어) + 로드셀, USB 카메라, `llama-server`, GGUF, YOLO 가중치, `pyserial`·`paho-mqtt`·`ultralytics`·`opencv`.

```bash
# 저울에 빈 트레이만 올린 상태에서 (Uno가 재시작하며 영점을 잡는다)
bash demo/live_view/demo.sh

# 화면: 기본은 Jetson 로컬 전용(127.0.0.1:8000)이므로 노트북에서는 터널로 연다
ssh -N -L 8000:127.0.0.1:8000 <user>@<jetson>     # 그다음 http://localhost:8000

# 터미널 로그 (주문 수신, LLM 턴, 함수 호출, guard 차단)
tail -f ~/.cache/eig_live/logs/live.log

# 종료
bash demo/live_view/down.sh
```

화면에서 하는 일:

1. 빈 트레이에서 무게가 0 g 근처인지 확인하고, 아니면 **영점 잡기**를 누른다.
2. **주문 넣기** 칸에서 시나리오 버튼을 누른다. 주문 JSON이 채워지고 준비할 트레이 상태가 나온다. JSON은 직접 고쳐도 된다.
3. 트레이를 차리고 카메라를 맞춘다. **카메라 OK**(필요한 개수가 3회 연속 일치)와 **무게 OK**(예상 무게 ±40 g) 배지가 초록색이 되면 **주문 보내기**를 누른다. 주황색인 채로 누르면 한 번 되묻는다.

터미널에서 보낼 수도 있습니다.

```bash
bash demo/live_view/order.sh test_0073 test_0139          # 평가셋 예시 (기대값과 OK/DIFF 비교 출력)
bash demo/live_view/order.sh "note:음료수 하나 추가해 주세요"   # 손님 요청사항
bash demo/live_view/order.sh "staff:손님이 현장에서 음료 한 병 추가 주문하셨어"   # 직원 발화
```

## 설정

`config.sh`의 기본값을 환경변수나 `~/.eig_live.env`(다른 파일이면 `EIG_LIVE_ENV`로 지정)로 바꿉니다. 기기마다 다른 경로는 저장소에 넣지 않습니다.

| 변수 | 기본값 | 뜻 |
|---|---|---|
| `LIVE_PYTHON` | `python3` | ultralytics·cv2·pyserial·paho-mqtt가 있는 파이썬 |
| `LLAMA_SERVER` | `llama-server` | `llama-server` 실행 파일 |
| `LLM_GGUF` | `~/models/edge-guard-qwen35-4b-Q4_K_M.gguf` | 모델 파일 |
| `LLAMA_ARGS` | `-c 4096 -ngl 99 --jinja --reasoning-budget 0 -np 1 --cache-ram 0` | 서버 옵션 |
| `YOLO_WEIGHTS` | `vision/models/yolo11n_serving4_real_v1_best.pt` | YOLO 가중치 |
| `SERIAL_PORT` / `CAMERA` | `/dev/ttyACM0` / `0` | Arduino 포트, 카메라 번호 |
| `MQTT_HOST` / `MQTT_PORT` | `127.0.0.1` / `1883` | 브로커 |
| `LIVE_HOST` / `LIVE_PORT` | `127.0.0.1` / `8000` | 화면 서버 바인드 주소 |
| `LIVE_STATE` | `~/.cache/eig_live` | 로그·pid 파일 폴더 |
| `LIVE_NO_USER_SITE` | `0` | `1`이면 `~/.local` 패키지를 무시 (아래 메모) |
| `LIVE_PYTHONPATH_EXTRA` | (없음) | 추가 `PYTHONPATH` |

`live.sh` 뒤에 붙인 인자는 `orchestrator.main`으로 넘어갑니다. 예: `bash demo/live_view/live.sh --guard off --condition C2`.

## 알아 둘 것

- **화면에는 인증이 없습니다.** 영점 잡기와 주문 발행이 가능하므로 기본은 로컬 전용입니다. `LIVE_HOST`를 넓히기 전에 어떤 네트워크에 열리는지 확인하세요. 임시 브로커도 127.0.0.1에만 열립니다.
- **`live.sh`를 다시 실행하면 Uno가 재시작합니다.** 음식이 올라간 채로는 `KEEP_TARE=1 bash demo/live_view/live.sh`를 쓰세요(영점·LCD 유지). LCD 글자가 깨졌을 때는 반대로 빈 트레이에서 그냥 다시 실행하면 Uno가 재시작하며 LCD 초기화를 다시 합니다(펌웨어는 부팅 때만 LCD를 초기화함).
- **Uno 부팅 대기**: `ArduinoSerialBridge` 기본 2초로는 부팅(약 4.5초) 중에 나온 `READY`가 첫 `READ` 응답으로 읽혀 주문 처리 중 예외가 납니다. 이 도구는 6초를 기다리고, 무게 읽기 오류(`ERR UNSTABLE` 등)는 6회까지 다시 읽습니다.
- **Jetson의 cuDNN 충돌**: `~/.local`에 pip로 깔린 cuDNN이 시스템 cuDNN보다 먼저 잡히면 `.pt` 추론이 `GET was unable to find an engine` 오류로 실패합니다. `LIVE_NO_USER_SITE=1`로 피할 수 있고, 이때 `~/.local`에만 있는 `paho`·`serial`은 심볼릭 링크를 모은 폴더를 `LIVE_PYTHONPATH_EXTRA`로 넘깁니다.
- **GGUF와 Docker 이미지**: 2026-12-10에 Docker `llama-server` 이미지로는 이 GGUF가 뜨지 않아 llama.cpp를 직접 빌드한 실행 파일(`LLAMA_SERVER`)을 썼습니다.
- YOLO 모델은 실시간 영상과 `inspect_tray`가 한 프로세스에서 하나를 같이 씁니다. 따로 YOLO 프로세스를 띄우면 8GB에서 스왑이 생깁니다.

## 테스트

하드웨어 없이 임시 브로커와 시나리오 파일만 확인합니다.

```bash
python3 -m demo.live_view.test_live_view
```
