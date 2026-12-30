# agent-self-improve-loop

에이전트의 자기 보고를 믿지 말고, 격리 채점·해시 승인·살아있는 지도로 지침을 검증·개선하는 하네스야.

- `run`이 복사본에서 지침을 고치고 채점해. `promote`는 다시 채점한 뒤 원본을 백업하고 교체해.
- `route`가 최근 7일의 실패를 세고 검사 6종 중 필요한 걸 골라. 2회 이상 반복되거나 지침이 90줄 이상이면 GEPA도 선택해.
- 전역 지침을 바꾸려면 후보를 만든 뒤 기록한 최신 `prompt_edit` 라우트의 필수 검사를 통과하고 `promote --sha256 <hash>`로 승인해야 해.
- 지도는 마지막 관측 시각과 수집 시각을 따로 기록해. 오래됐다는 표시가 있으면 그걸 먼저 봐.

## 성적표

설치본 감사에서 지속가능성 4/10, 정확성 5/10, 단순성 4/10을 받았어.
수정 전후 자체 함정 테스트는 제한 통과 포함 **3/5 → 5/5**. 라우터를 쓴 세션은 0/5 → 4/5였어.
기록 조회 한 건은 여전히 라우터를 건너뛰어. 실사용 효과는 아직 확인 전이야.

## 30초 퀵스타트

POSIX 환경과 Python 3.9 이상이면 돼. 데모는 모델을 호출하지 않아.

```sh
git clone https://github.com/kwj8677/agent-self-improve-loop.git && cd agent-self-improve-loop
demo=$(mktemp -d "${TMPDIR:-/tmp}/demo.XXXXXXXX")
mkdir "$demo/src" && echo demo > "$demo/src/AGENTS.md"
export LOOP_BLACKBOX_DIR="$demo/box"
python3 loop.py run "$demo/src" --rounds 1 --mutator "$PWD/demo-edit" \
  --judge python3 "$PWD/presets/agents-md/judge.py" > "$demo/run.log"
run=$(head -1 "$demo/run.log"); tail -1 "$demo/run.log"
diff -u "$demo/src/AGENTS.md" "$run/v1.txt" || true
python3 loop.py promote "$run"
cat "$demo/src/AGENTS.md"     # Run tests before commit.
```

[영문 README](README.md) · [파일 지도](README.md#repository-map) · [검사 선택](ROUTING.md) · [환경 지도](TOPOLOGY.md) · [보안](SECURITY.md)
