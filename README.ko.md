# agent-self-improve-loop

[![CI](.github/ci.svg)](.github/workflows/ci.yml) [![MIT](.github/license.svg)](LICENSE) [![Python](.github/python.svg)](loop.py)

외부 명령으로 에이전트 지침을 채점하고 개선해 통과한 최우수본을 설치한다. [English](README.md)

    원본 → v0 → 임시 복제본 → 채점기 → 마스킹한 이력
                   ↑                     ↓
                   └──── 후보 ← 외부 변이 명령
    통과 우승본 → 재검사 → 백업 → 원자적 교체

```mermaid
flowchart LR
  A[Source] --> B[v0]
  B --> C[Fresh copy]
  C --> D[Grader]
  D --> E[History]
  E --> F[Mutator]
  F --> C
  E --> G{Passing leader?}
  G -->|yes| H[Digest and recheck]
  H --> I[Backup and replace]
```

## Repository map

|File|역할|
|---|---|
|[loop.py](loop.py)|명령 처리, 순위 결정, 파일 교체|
|[test_loop.py](test_loop.py)|하위 프로세스 회귀 검사|
|[demo.sh](demo.sh)|임시 실험 실행|
|examples/agents-md/{AGENTS.md,grade.py,propose.py}|초기 지침, 규칙 검사기, 압축기|
|examples/freezedetect/grade.py|영상 판정기|
|[Architecture](docs/architecture.md)|저장 방식과 중단 지점|
|[CI](.github/workflows/ci.yml)|Python 3.9 / 3.12|
|[SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md)|위협 모델과 변경 이력|

## 빠른 시작

Linux와 Python 3.9 이상이 필요해. CI에서는 Python 3.9와 3.12를 검사해. 저장소를 복제하거나 릴리스 압축을 풀고 `loop.py`를 실행하면 돼. 표준 라이브러리만 쓰므로 패키지 설치는 필요 없어.

```sh
git clone https://github.com/kwj8677/agent-self-improve-loop.git
cd agent-self-improve-loop
python3 loop.py --version
sh demo.sh
```

```text
{"event": "init", "version": "v0"}
{"event": "eval", "version": "v0", "parent": null, "passed": false, "digest": "f381b613d66eb41571cee93151b0591a4067600977337e32c21e4d21140d2bfe", "score": 1, "bytes": 24, "reason": "exit=0 Missing Run tests."}
{"event": "eval", "version": "v1", "parent": "v0", "passed": true, "digest": "41a6ab82a7b93c79509151a232faabdbb953e7019cf1d641efc6917212e4e760", "score": 2, "bytes": 23, "reason": "exit=0 OK"}
{"event": "eval", "version": "v2", "parent": "v1", "passed": true, "digest": "41a6ab82a7b93c79509151a232faabdbb953e7019cf1d641efc6917212e4e760", "score": 2, "bytes": 23, "reason": "exit=0 OK"}
{"event": "promote", "version": "v1"}
Be concise.
Run tests.
```

### 오프라인 사례

합성 지침과 정해진 규칙을 쓰는 오프라인 예제야. 초기본에 규칙 하나가 빠져 평가에 실패해. 변이 명령이 누락된 규칙을 추가하고 중복을 제거해. 두 후보의 점수와 크기가 같아서 먼저 나온 후보를 선택해. 다시 채점한 뒤 복사본을 백업하고 교체해. 이 예제에서 측정하는 값은 규칙 충족 여부와 바이트 수야.

## CLI

```sh
work=$(mktemp -d)
cp examples/agents-md/*.* "$work/"
f="$work/AGENTS.md"
python3 loop.py init "$f" --grader 'python3 grade.py' --mutator 'python3 propose.py' --limit 11264 --timeout 10
python3 loop.py eval "$f" || test "$?" = 1
python3 loop.py mutate "$f" --rounds 1
python3 loop.py status "$f"
python3 loop.py promote "$f"
```

새 복사본에서 폴더당 UTF-8 파일 하나를 지정한다. 위 숫자가 기본값이며 양의 정수만 받는다. 각 단계에서 --help로 확인한다.

- init은 --grader 필수, --mutator 선택이다. 줄바꿈도 바이트에 포함하고 타임아웃은 플러그인 호출마다 초 단위로 적용한다.
- eval은 항상 v0를 채점한다. mutate는 평가 이력과 변이 명령이 필요하다. 매회 현재 선두를 부모로 쓴다.
- status는 전체 사건 뒤에 leader를 출력한다. 평가 전에는 null이다. 버전별 최신 평가만 사용하며 통과, 높은 점수, 짧은 바이트, 먼저 등록된 순으로 고른다.
- promote는 v0도 선택한다. 종료 코드 0은 성공, 1은 이전 통과 여부와 무관하게 마지막 평가 실패, 2는 사용법·상태·변이·승격 오류다.

```text
.loop.lock                 flock
.loop/config               JSON (file, grader, mutator, limit, timeout, action)
.loop/v0                   original
.loop/v1 ...               proposals
.loop/history.jsonl        init / eval / error / blocked / promote
```

## 플러그인 계약

```text
grader stdin  {"text": string}
mutator stdin {"text": string, "history": object[], "limit": integer, "goal": string}
grader stdout {"pass": boolean, "score": finite number, "reason": string}
```

명령은 셸 확장 없이 shlex로 나눈다. 호출마다 대상 폴더에서 .git, .loop, *.bak, 심볼릭 링크를 뺀 새 복사본을 만든다. 대상에는 입력 문장이 들어간다. 최근 사건 최대 10개를 전달하며 평가에는 버전, 부모, 바이트, 해시, 통과 여부, 점수, 마스킹한 사유가 담긴다.

채점기는 stdout 마지막 줄만 읽고 종료 0과 true를 모두 요구한다. 잘못된 JSON, 필드 누락, 시간 초과는 점수 null로 탈락한다. 변이기는 0으로 종료하고 공백뿐인 출력을 피하며 전체 교체문만 쓴다. 끝 줄바꿈도 계산한다. 상한 초과본은 저장 후 채점 전에 탈락한다. 변이 오류는 실행을 멈춘다.

grade.py

```python
import json, sys
ok = "Run tests." in json.load(sys.stdin)["text"]
print(json.dumps({"pass": ok, "score": int(ok), "reason": "test rule"}))
```

propose.py

```python
import json, sys
request = json.load(sys.stdin)
print(request["text"].strip() + "\nRun tests.")
```

## 복구

|조건과 결과|검토 후 실행|
|---|---|
|원본 변경으로 차단|`diff .loop/v0 "$f"`|
|후보 해시 불일치로 차단|`mv .loop "$review/state"`|
|재채점 실패나 점수 변경으로 차단|`python3 loop.py status "$f"`|
|백업 존재로 덮어쓰기 차단|`mv -i "$f.bak" "$review/original.bak"`|
|출력 오류로 평가 실패|`python3 loop.py eval "$f"`|
|승격 후 복구|`cp "$f.bak" "$f"`|

증거를 옮기기 전에 프로젝트 바깥에 새 비공개 폴더를 만들고 `review`로 지정해.

대상 폴더에서 f=AGENTS.md로 지정한다. 상태를 옮겼으면 증거를 보존하고 다시 초기화한다.

## Security / 보안

플러그인과 상태를 신뢰해야 한다. 상대 경로 쓰기만 격리한다. 환경 변수, 네트워크, 절대 경로 접근이 가능하다. 마스킹은 일부만 처리하므로 비밀 입력을 금지한다. 선두 하나만 따라가므로 개선이 멈출 수 있다. [Security](SECURITY.md)

## Video

```sh
python3 examples/freezedetect/grade.py demo.mp4
ffmpeg -nostdin -i demo.mp4 -an -vf freezedetect=n=-60dB:d=2 -f null -
```

인자 또는 ffmpeg가 없으면 SKIP과 코드 1을 반환한다. 2초 기준 freeze_start가 나오면 종료 0이어도 탈락한다. 디코딩 실패도 탈락한다. 스텁만 검증했다. 지침과 독립적으로 고정 영상을 검사한다.
