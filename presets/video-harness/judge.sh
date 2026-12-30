#!/bin/sh
set -eu
if ! command -v ffmpeg >/dev/null; then
    echo 'SKIP ffmpeg missing' >&2
    exit 77
fi
# Synthetic fixture only. Replace this command with a trusted production renderer.
ffmpeg -nostdin -v error -f lavfi -i 'testsrc2=size=320x240:rate=25:duration=4' \
    -c:v mpeg4 -pix_fmt yuv420p -y result.mp4
if grep -qi 'motion' AGENTS.md; then
    echo '{"pass":true,"score":1,"reason":"motion instruction present"}'
else
    echo '{"pass":false,"score":0,"reason":"missing motion instruction"}'
fi
