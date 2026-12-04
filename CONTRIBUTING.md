# 협업 지침서

`edge-injection-guard` 팀이 함께 작업하는 규칙입니다. 작업을 시작하기 전에 한 번 읽어 주세요.

---

## 1. 한눈에 보기

```
main 최신화 → 브랜치 생성 → 작업·커밋 → 작업 보고서(md) 작성 → 푸시·PR 생성
→ 팀원에게 공유 → 전원 확인 + 코드 검증 → 머지 → 브랜치 삭제
```

- **`main`에 직접 커밋·푸시하지 않습니다.** 모든 변경은 브랜치 → PR → 리뷰 → 머지 순서로 들어갑니다.
- 머지는 **나머지 팀원 2명이 모두 Approve** 한 뒤에 합니다.

---

## 2. 브랜치

### 2.1 이름 규칙

```
<타입>/<작업자>-<기능>
```

| 항목 | 규칙 | 예 |
|---|---|---|
| 타입 | 아래 표의 타입 중 하나 | `feat` |
| 작업자 | 영문 이름 (소문자) | `hansol`, `minwoo`, `myeongseop` |
| 기능 | 영문 소문자, 단어는 `-`로 연결, 짧게 | `guard`, `yolo-trt`, `attack-dataset` |

| 타입 | 언제 |
|---|---|
| `feat` | 새 기능 (코드, 펌웨어, 스크립트) |
| `fix` | 버그 수정 |
| `exp` | 실험 실행·결과 추가 (`experiments/`) |
| `data` | 데이터셋 추가·수정 (`dataset/`) |
| `docs` | 문서만 변경 (보고서, 기획서, 회로도) |
| `refactor` | 동작은 그대로, 구조만 개선 |
| `chore` | 설정, 의존성, 폴더 정리 등 |

예:
```
feat/hansol-guard
feat/minwoo-yolo-trt
data/myeongseop-attack-dataset
fix/hansol-loadcell-drift
exp/myeongseop-c1-c2
```

### 2.2 브랜치 만들기

```bash
git switch main
git pull origin main
git switch -c feat/hansol-guard
```

- 브랜치 하나에는 **기능 하나**만 담습니다. 크면 나눠서 PR을 여러 번 올립니다.
- 작업이 길어지면 중간에 `main`을 받아와 충돌을 미리 줄입니다.

```bash
git fetch origin
git rebase origin/main      # 충돌 나면 해결 후 git rebase --continue
git push --force-with-lease # rebase 후에는 이 옵션으로 푸시
```

---

## 3. 커밋 메시지

이 리포는 `[타입] 요약` 형식을 씁니다.

```
[타입] 무엇을 했는지 한 줄 요약

(선택) 본문: 왜 바꿨는지, 무엇이 달라지는지
```

| 규칙 | 좋은 예 | 나쁜 예 |
|---|---|---|
| 타입은 브랜치 타입과 같은 목록 + `demo` | `[feat] guard에 무게 허용오차 검사 추가` | `guard 수정` |
| 요약은 50자 안쪽, 마침표 없음 | `[fix] HX711 초기값 튀는 문제 수정` | `[fix] 고침.` |
| "무엇을 했는지"가 보이게 | `[data] 공격 요청사항 영어 유형 40개 추가` | `[data] 데이터` |
| 한 커밋 = 한 가지 변경 | 기능 따로, 포맷 정리 따로 | 기능 + 무관한 파일 정리를 한 번에 |

- 한국어로 써도 됩니다. 코드 이름(`inspect_tray`, `HX711`)은 그대로 씁니다.
- 본문은 "왜"가 필요할 때 씁니다. 예:

```
[fix] guard 허용오차를 측정값 기반으로 변경

고정 ±30g으로는 생수 2병 이상일 때 정상 트레이도 missing으로 판정됨.
반복 측정 20회 표준편차의 3배와 30g 중 큰 값으로 변경.
```

- 커밋하면 안 되는 것: 모델 파일(`*.gguf`, `*.engine`), 큰 영상, API 키·비밀번호, `.env`.
  모델·영상은 Release나 외부 링크로 공유합니다.

---

## 4. 작업 보고서 (md)

PR을 올릴 때 **작업 보고서**를 md 파일로 함께 올립니다. 팀원은 코드보다 이 보고서를 먼저 읽고 무엇을 확인할지 파악합니다.

- 위치: `docs/worklogs/YYYY-MM-DD-<작업자>-<기능>.md`
  예: `docs/worklogs/2026-12-05-hansol-guard.md`
- 양식: [`docs/worklogs/TEMPLATE.md`](docs/worklogs/TEMPLATE.md)를 복사해서 채웁니다.
- 보고서는 PR 브랜치에 같이 커밋합니다 → 머지되면 `main`에 작업 기록이 남습니다.
- 보고서는 기말 보고서 쓸 때 그대로 재료가 되니, **측정값·그래프·실패 사례**는 꼭 남겨 주세요.

---

## 5. Pull Request

### 5.1 PR 올리기

```bash
git push -u origin feat/hansol-guard
```
GitHub에서 **base: `main` ← compare: 내 브랜치**로 PR을 만듭니다.
PR 본문에는 양식([`.github/pull_request_template.md`](.github/pull_request_template.md))이 자동으로 채워집니다.

### 5.2 PR 제목

커밋 메시지와 같은 형식입니다. 머지할 때 이 제목이 `main`의 커밋 메시지가 됩니다.

```
[feat] 실행 전 검증(guard) 구현
[exp] C1·C2 공격 성공률 측정 결과 추가
```

### 5.3 PR 본문 작성 규칙

| 항목 | 내용 |
|---|---|
| 작업 내용 | 무엇을 했는지 3~5줄 요약 |
| 작업 보고서 | `docs/worklogs/…md` 경로 |
| 확인 방법 | 리뷰어가 **직접 실행해 볼 수 있는** 명령어·순서 |
| 결과 | 측정값, 스크린샷, 시리얼 로그, 시연 영상 등 |
| 영향 범위 | 다른 역할군 코드·인터페이스(`count_items`, `inspect_tray`, `llm/tools.json`)를 바꿨는지 |
| 남은 일 / 알려진 문제 | 이번 PR에서 안 한 것, 아직 불안정한 것 |

- **인터페이스를 바꾸는 PR은 제목이나 본문 맨 위에 `⚠️ 인터페이스 변경`** 이라고 적고, 해당 역할군 담당자를 꼭 리뷰어로 지정합니다.
- 아직 작업 중이면 **Draft PR**로 올립니다. 리뷰 요청은 Draft를 해제할 때 합니다.

### 5.4 팀원에게 공유

PR을 올리면 팀 채팅방에 아래처럼 공유합니다.

```
[PR] [feat] 실행 전 검증(guard) 구현
PR: <PR 링크>
보고서: <docs/worklogs/... 파일 링크>
확인 부탁: 민우(inspect_tray 형식), 명섭(guard 로그 형식)
```

---

## 6. 리뷰와 머지

### 6.1 리뷰어가 할 일

1. 작업 보고서를 읽는다.
2. 코드를 본다. 궁금한 점·문제는 해당 줄에 코멘트를 단다.
3. **브랜치를 받아서 직접 실행해 본다** (확인 방법대로).
   ```bash
   git fetch origin
   git switch feat/hansol-guard
   ```
4. 문제없으면 **Approve**, 고칠 게 있으면 **Request changes** + 이유.

리뷰 체크리스트:
- [ ] 보고서의 확인 방법대로 실행했을 때 똑같이 동작한다
- [ ] 다른 역할군과의 인터페이스가 깨지지 않는다
- [ ] 하드코딩된 경로·포트·비밀값이 없다
- [ ] 측정 결과가 있다면 수치와 조건(모델, 양자화, 반복 횟수)이 적혀 있다
- [ ] 커밋하면 안 되는 파일(모델, 큰 영상, `.env`)이 없다

### 6.2 머지 조건

- [ ] 나머지 팀원 **2명 모두 Approve**
- [ ] 모든 코멘트가 해결됨 (Resolve)
- [ ] `main`과 충돌 없음

### 6.3 머지 방법

- **PR 작성자가 직접** GitHub에서 **Squash and merge** 로 머지합니다.
  (브랜치의 커밋들이 PR 제목 한 줄로 합쳐져서 `main` 기록이 깔끔해집니다.)
- 머지 후 브랜치를 삭제합니다 (GitHub의 *Delete branch* 버튼).
- 각자 로컬도 정리합니다.

```bash
git switch main
git pull origin main
git branch -d feat/hansol-guard
```

---

## 7. 급할 때

- **시연 직전 긴급 수정**도 브랜치 + PR로 올리되, 리뷰어 1명 Approve로 머지할 수 있습니다. 이 경우 PR 본문에 `긴급` 이라고 적고, 다음 날 나머지 팀원이 사후 확인합니다.
- 실수로 `main`에 직접 푸시했다면 되돌리지 말고 팀 채팅방에 바로 알리고, 그 커밋에 대한 확인을 사후 PR(리뷰용)로 받습니다.
