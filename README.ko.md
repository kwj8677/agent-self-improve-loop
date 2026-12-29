# agent-self-improve-loop

![Python](https://img.shields.io/badge/Python-3.9%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green)

외부 명령으로 에이전트 지침을 채점하고 개선해 통과한 최우수본을 설치한다. [English](README.md)

    원본 → v0 → 임시 복제본 → 채점기 → 마스킹한 이력
                   ↑                     ↓
                   └──── 후보 ← 외부 변이 명령
    통과 우승본 → 재검사 → 백업 → 원자적 교체

## 30초 데모

Linux와 Python 3.9 이상에서 저장소 루트 기준으로 실행한다. 추가 패키지 없이 채점 사유에서 빠진 규칙을 찾아 넣고 중복을 제거한다.
```sh
sh demo.sh
python3 -m unittest -v
```

실제 출력 일부:

```text
{"event": "promote", "version": "v1"}
Be concise.
Run tests.
```

## CLI

```sh
file=examples/agents-md/AGENTS.md
python3 loop.py init "$file" --grader 'python3 grade.py' --mutator 'python3 propose.py'
python3 loop.py eval "$file" || test "$?" = 1
python3 loop.py mutate "$file" --rounds 2
python3 loop.py status "$file"
python3 loop.py promote "$file"
```

폴더마다 UTF-8 파일 하나를 지정한다. 새 실험은 새 복사본에서 시작한다.

|명령과 FILE|동작|
|---|---|
|init --grader CMD [--mutator CMD]|v0 저장. 기본 --limit 11264바이트, --timeout 명령당 10초|
|eval|v0 채점|
|mutate --rounds N|기본 1회 제안과 채점. 통과 여부, 높은 점수, 작은 바이트 순으로 선택|
|status|.loop/history.jsonl 이력과 선두 조회|
|promote|후보 해시 확인 후 재채점 통과와 동일 점수 요구|

명령 앞뒤에 --help 사용 가능. 종료 코드 0은 성공, 1은 마지막 평가 실패, 2는 사용법·상태·제안 오류다.

## 플러그인 계약

명령은 셸 인용 규칙으로 나누고 셸 확장 없이 실행한다. 매번 .git, .loop, 심볼릭 링크와 백업을 제외한 복제본에서 원래 이름으로 후보를 읽는다. 종료 코드 0과 true가 모두 필요하다. stdout 마지막 줄에 유한한 숫자 점수와 문자열 사유를 담는다.

```json
{"pass":false,"score":1,"reason":"Missing Run tests."}
```

변이기는 stdin JSON으로 text, history(최근 10건), limit, goal을 받는다. stdout에 UTF-8 전체 교체문만 쓰고 0으로 종료한다. 상한 초과 시 채점 전에 탈락한다.

|작업|결과|
|---|---|
|실패 또는 원본 변경|원본 유지|
|승격|FILE.bak 신규 생성 후 FILE 교체|
|복구|`cp "$file.bak" "$file"` 실행|

## 한계

신뢰하는 명령과 로컬 상태가 필요하다. 복제는 상대 경로 쓰기만 격리한다. 환경 변수, 네트워크, 호스트 접근이 가능하다. 사유 마스킹은 일부 패턴만 인식하며 후보 원문은 로컬에 저장하므로 비밀을 입력하지 않는다. 작은 프로젝트와 짧은 출력을 권장한다. 잠금은 CLI끼리만 적용된다. 선두 하나만 따라가므로 개선이 멈출 수 있다.

`python3 examples/freezedetect/grade.py`는 인자가 없으면 SKIP과 실패를 반환한다. 영상 경로를 붙이면 2초 이상 정지를 거른다. 실제 영상은 미검증이며 지침으로 영상을 생성하려면 별도 연결이 필요하다.
