#!/bin/sh
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp examples/agents-md/*.* "$work/"
file="$work/AGENTS.md"
python3 loop.py init "$file" --grader 'python3 grade.py' --mutator 'python3 propose.py'
python3 loop.py eval "$file" || test "$?" = 1
python3 loop.py mutate "$file" --rounds 2
python3 loop.py promote "$file"
cat "$file"
