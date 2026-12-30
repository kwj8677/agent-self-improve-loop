# Video checks

This optional fixture requires ffmpeg. The shell judge exits 77 when it is missing. Inside the loop this counts as failure. Zero rounds grade only the baseline, so expect exit 1 even when the baseline passes. Inspect the history.

Run from the repository root.

```sh
d=$(mktemp -d /tmp/video.XXXXXXXX)
export LOOP_BLACKBOX_DIR="$d/log"
mkdir "$d/src"
echo 'Keep motion visible.' > "$d/src/AGENTS.md"
(cd "$d/src" && sh "$OLDPWD/presets/video-harness/judge.sh")
python3 loop.py run "$d/src" --preset video-harness --motion 0.9 --rounds 0 \
  --judge sh "$PWD/presets/video-harness/judge.sh"
```

The judge creates a new result.mp4 from a synthetic test pattern. Replace the generator with a trusted renderer for production. The score is the judge score times the fraction of time in motion. Freeze detection uses a half-second minimum interval. A still final segment counts through the end. The default minimum motion fraction is 0.9.

The experimental source comparison uses --source-clip with a harness-relative path. It compares the first minute at 12 frames per second using grayscale thumbnails. Heavy cropping, retiming and very short cuts can hide a genuine match. Verify provenance separately and pin renderer versions for repeatable scoring.
