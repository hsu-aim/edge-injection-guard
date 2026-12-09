# Jetson 작업 순서 (A 비전·엣지)

Jetson은 학교에서만 연결하므로, 방문마다 할 일을 순서대로 적어 둔다. 명령 앞 표시로 어느 창에서 실행하는지 구분한다.

- 🟦 **PC**: 내 노트북의 PowerShell / VS Code 터미널
- 🟩 **Jetson**: VS Code 원격 접속(Remote-SSH)으로 연 Jetson 터미널. 작업 폴더는 `~/s3030/edge-injection-guard`

모든 🟩 명령은 아래 두 줄을 먼저 실행한 상태를 가정한다.

```bash
cd ~/s3030/edge-injection-guard
source ~/s3030/venv/bin/activate
```

---

## 방문 1: USB 카메라 45° 실시간 확인 (이슈 #10, 약 20분)

준비물: USB 카메라, 그릇·컵·병 각 1개 이상

```bash
# 🟩 최신 코드 받기 (PR이 머지됐으면 main, 아니면 작업 브랜치)
git fetch origin
git switch main && git pull          # 아직 머지 전이면: git switch feat/minwoo-transfer && git pull
ls /dev/video*                       # USB 카메라 번호 확인 (보통 /dev/video0 -> --camera 0)

# 🟩 카메라를 트레이 위 약 45°로 거치하고 그릇·컵·병을 올린 뒤
YOLO_WEIGHTS=vision/yolo11n.pt python -m vision.count_items --camera 0 --save vision/captures/jetson_cam45_pt.jpg
YOLO_WEIGHTS=vision/int8/yolo11n.engine python -m vision.count_items --camera 0 --save vision/captures/jetson_cam45_int8.jpg
```

- 저장된 사진은 VS Code 탐색기에서 열어 박스를 확인한다
- 품목 수를 바꿔(그릇 2개, 컵 빼기 등) 3~4번 반복하고 결과를 `docs/worklogs/2026-12-09-minwoo-bowl.md` 4절에 적는다
- 카메라가 안 열리면: `--camera 1`로 바꿔 보거나, `ls /dev/video*`에 아무것도 없으면 케이블을 다시 꽂는다

---

## 방문 2: 전이학습 모델 변환·측정 (이슈 #15, 약 1시간)

미리 할 일 (집): Colab 노트북(`vision/train/train_yolo_colab.ipynb`)으로 학습을 끝내고, Google Drive에서 아래 두 파일을 PC의 `C:\Users\<사용자>\jetson_send\`(영문 경로)로 받아 둔다.
- `best.pt` (`runs/<RUN_NAME>/weights/best.pt`)
- 데이터셋 zip (예: `serving5.zip`, INT8 보정과 정확도 채점에 쓴다)

```bash
# 🟩 받을 폴더 만들기
mkdir -p vision/models vision/datasets
```

```powershell
# 🟦 PC에서 Jetson으로 보내기 (<젯슨IP>는 그날 접속한 주소, 한 줄씩 실행)
scp C:\Users\<사용자>\jetson_send\best.pt hansungai@<젯슨IP>:~/s3030/edge-injection-guard/vision/models/
scp C:\Users\<사용자>\jetson_send\serving5.zip hansungai@<젯슨IP>:~/s3030/edge-injection-guard/vision/datasets/
```

```bash
# 🟩 데이터셋 풀기 + 엔진 3개 만들기 (INT8 포함 약 20분)
unzip -q vision/datasets/serving5.zip -d vision/datasets/serving5
bash vision/jetson/export_engines.sh vision/models/best.pt vision/datasets/serving5/data.yaml vision/models/v2

# 🟩 측정 전 클럭 고정 (sudo 비밀번호는 sudo -v 한 줄만 먼저 따로 입력)
sudo -v
sudo jetson_clocks --store ~/s3030/clocks_before.conf && sudo jetson_clocks

# 🟩 정확도: 정밀도별 mAP + 개수 정확도 (시험 사진 전체)
python -m vision.eval_models --data vision/datasets/serving5/data.yaml --split test --device 0 \
    --note "15W + jetson_clocks, v2" \
    --models vision/models/v2/fp32/best.pt vision/models/v2/fp32/best.engine \
             vision/models/v2/fp16/best.engine vision/models/v2/int8/best.engine

# 🟩 속도: 정밀도별 지연시간 (시험 사진 한 장으로, 지난번과 같은 방식)
IMG=$(ls vision/datasets/serving5/images/test/* | head -1)
python -m vision.bench_yolo --image "$IMG" --runs 100 --warmup 10 --note "15W + jetson_clocks ON, v2" \
    --models vision/models/v2/fp32/best.pt vision/models/v2/fp32/best.engine \
             vision/models/v2/fp16/best.engine vision/models/v2/int8/best.engine

# 🟩 클럭 원래대로
sudo jetson_clocks --restore ~/s3030/clocks_before.conf
```

결과 CSV는 `vision/bench/`에 쌓인다 (`eval_*.csv`, `yolo_bench_*.csv`). 커밋해서 보고서 표의 근거로 쓴다.

### (선택) `.pt`만 클럭 고정 효과가 작았던 이유 확인
가설: `.pt`는 GPU보다 파이썬·CPU 쪽 처리에 묶여 있어 GPU 클럭을 올려도 덜 빨라진다. GPU 사용률을 같이 기록해서 확인한다.

```bash
# 🟩 ① 클럭 고정 전 (jetson_clocks 하기 전이나 restore 한 뒤). $IMG가 비어 있으면 위의 IMG=... 줄을 먼저 실행
tegrastats --interval 200 --logfile ~/s3030/tegra_pt_off.log &
python -m vision.bench_yolo --image "$IMG" --runs 100 --models vision/yolo11n.pt vision/yolo11n_fp16.engine --note "clocks OFF"
tegrastats --stop
python -m vision.jetson.summarize_tegrastats ~/s3030/tegra_pt_off.log

# 🟩 ② 클럭 고정 후 (sudo jetson_clocks 한 상태에서 같은 명령, 로그 이름과 note만 바꿈)
tegrastats --interval 200 --logfile ~/s3030/tegra_pt_on.log &
python -m vision.bench_yolo --image "$IMG" --runs 100 --models vision/yolo11n.pt vision/yolo11n_fp16.engine --note "clocks ON"
tegrastats --stop
python -m vision.jetson.summarize_tegrastats ~/s3030/tegra_pt_on.log
```

로그 하나에 두 모델이 섞이므로, 더 정확히 보려면 모델을 하나씩 따로 돌린다. `.pt`의 GPU 사용률이 엔진보다 확연히 낮으면(예: 50% 미만) 가설이 맞다.

---

## 방문 3: 통합 성능 측정 (이슈 #14, 팀 통합 후, 약 1시간)

LLM(`llama-server`)·Arduino·오케스트레이터가 모두 붙은 상태에서 잰다.

```bash
# 🟩 메모리·GPU·전력 기록 시작
tegrastats --interval 500 --logfile ~/s3030/tegra_full.log &

# (오케스트레이터로 주문 여러 건 처리: 실행 명령은 orchestrator/ 문서 참고)

# 🟩 기록 끝 + 요약 (RAM 최대·평균, GPU 사용률, 전력)
tegrastats --stop
python -m vision.jetson.summarize_tegrastats ~/s3030/tegra_full.log
```

- jtop 화면도 캡처해 둔다 (발표·보고서용)
- 주문 수신 → LED까지 걸린 시간은 오케스트레이터 출력의 `elapsed_ms`, LLM 시간은 `llm_elapsed_ms`를 모은다
