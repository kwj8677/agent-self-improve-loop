# Instruction order

The offline mutator replaces the entire target. Use disposable fixtures. The judge awards one point for "Run tests" and one for "Run tests before commit", ignoring case. Both must match. Replace these text checks with task-specific behavior checks for real evaluations.

Run from the repository root.

```sh
d=$(mktemp -d /tmp/instructions.XXXXXXXX)
export LOOP_BLACKBOX_DIR="$d/log"
mkdir -p "$d/src/skills/demo"
for target in AGENTS.md CONTEXT.md skills/demo/SKILL.md; do
  echo demo > "$d/src/$target"
  python3 loop.py run "$d/src" --preset agents-md --file "$target" \
    --rounds 1 --mutator "$PWD/demo-edit" \
    --judge python3 "$PWD/presets/agents-md/judge.py" "$target"
done
```
